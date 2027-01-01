import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { ItemSpellRow, RulesetActivatableItem, RulesetCombatAction } from '@/features/rulesets/contracts/playContract'

export type { ItemSpellRow }
export { intentId } from '@/lib/intentId'

export function itemTakesTarget(
  item: { target?: string; spells?: ItemSpellRow[] } | null | undefined,
  spellRef?: string | null,
): boolean {
  if (item?.target !== 'ally' && item?.target !== 'creature') return false
  const chosen = spellRef ? itemSpellFor(item, spellRef) : null
  return chosen?.self_only !== true
}

export function itemTargetsFor<T extends { side?: string; is_dead?: boolean }>(
  targets: T[] | null | undefined,
  item: { target?: string } | null | undefined,
): T[] {
  const living = (targets || []).filter(target => target.is_dead !== true)
  return item?.target === 'creature' || item?.target === 'creatures' ? living : living.filter(target => target.side === 'party')
}

export function itemDockRef(item: RulesetActivatableItem | null | undefined): string {
  return String(item?.item_target || item?.item_ref || '')
}

export function itemTargetReady(
  item: RulesetActivatableItem | null | undefined,
  targetId: string,
): boolean {
  return Boolean(item && (!itemTakesTarget(item) || targetId))
}

export function explorationItemPayload(
  item: RulesetActivatableItem | null | undefined,
  actorId: unknown,
  itemRef: string,
  targetId: string,
): JsonRecord | null {
  if (!itemTargetReady(item, targetId)) return null
  const takesTarget = itemTakesTarget(item)
  return {
    type: 'exploration.activate_item',
    actor_id: String(actorId || ''),
    item_ref: itemRef,
    ...(takesTarget ? { target_id: targetId } : {}),
  }
}

export function itemSpellKey(row: { spell: string; slot_level?: number }): string {
  return `${row.spell}@${row.slot_level ?? 0}`
}

export function itemSpells(
  item: { spells?: ItemSpellRow[] } | null | undefined,
): ItemSpellRow[] {
  return item?.spells || []
}

export function itemSpellFor(
  item: { spells?: ItemSpellRow[] } | null | undefined,
  ref: string | null | undefined,
): ItemSpellRow | null {
  return itemSpells(item).find(row => itemSpellKey(row) === ref) || null
}

export function itemReadyToStage(
  item: { target?: string; spells?: ItemSpellRow[] } | null | undefined,
  targetId: string | null | undefined,
  spellRef: string | null | undefined,
): boolean {
  if (!item) return false
  if (itemTakesTarget(item, spellRef) && !targetId) return false
  return !itemSpells(item).length || Boolean(itemSpellFor(item, spellRef))
}

export function itemActivationPayload(input: {
  type: string
  actorId: string
  itemRef: string
  targetIds?: string[]
  needsTarget: boolean
  targetId?: string | null
  spell?: string | null
  slotLevel?: number | null
  branch?: string | null
  replicate?: JsonRecord | null
  wishText?: string | null
  removeCondition?: string | null
}): JsonRecord | null {
  if (!input.itemRef) return null
  if (input.needsTarget && !input.targetId) return null
  const payload: JsonRecord = {
    type: input.type,
    actor_id: input.actorId,
    item_ref: input.itemRef,
  }
  if (input.targetIds?.length) payload.target_ids = [...input.targetIds]
  if (input.spell) payload.spell = input.spell
  if (input.slotLevel) payload.slot_level = input.slotLevel
  if (input.needsTarget && input.targetId) payload.target_id = input.targetId
  if (input.removeCondition) payload.remove_condition = input.removeCondition
  if (input.branch) {
    payload.branch = input.branch
    if (input.replicate) payload.replicate = input.replicate
    if (input.wishText !== undefined && input.wishText !== null) payload.wish_text = input.wishText
  }
  return payload
}

export function lightExtraIntent(
  row: RulesetCombatAction,
  targetId: string,
): JsonRecord | null {
  const weapon = (row.weapons || [])[0]
  if (!weapon || !targetId) return null
  return {
    type: 'attack',
    actor_id: String(row.actor_id || ''),
    target_id: targetId,
    ...(weapon.weapon_ref
      ? { weapon_ref: String(weapon.weapon_ref) }
      : { attack_id: String(weapon.id) }),
    light_extra_attack: true,
  }
}

export function cleaveIntent(
  action: RulesetCombatAction,
  targetId: string,
): JsonRecord | null {
  const weapon = (action.weapons || [])[0]
  if (!weapon || !targetId) return null
  return {
    type: 'attack',
    actor_id: String(action.actor_id || ''),
    target_id: targetId,
    ...(weapon.weapon_ref
      ? { weapon_ref: String(weapon.weapon_ref) }
      : { attack_id: String(weapon.id) }),
    cleave_from: String(action.cleave_from || ''),
  }
}

export function lightRowsForTab(
  rows: RulesetCombatAction[],
  tab: string,
): RulesetCombatAction[] {
  return rows.filter(row => (tab === 'bonus' ? row.cost === 'bonus_action' : row.cost !== 'bonus_action'))
}

export function remainingAttacks(combat: JsonRecord | undefined): number {
  const economy = (combat?.economy ?? {}) as JsonRecord
  return Number(economy.attacks_remaining ?? 0)
}

const TERM_KEYS: Record<string, string> = {
  tutorial: 'rulesetTermTutorial',
  standard: 'rulesetTermStandard',
  challenging: 'rulesetTermChallenging',
  lethal: 'rulesetTermLethal',
  action: 'combatActionEcon',
  bonus_action: 'combatBonusEcon',
  reaction: 'rulesetTermReaction',
  slashing: 'rulesetDmgSlashing',
  piercing: 'rulesetDmgPiercing',
  bludgeoning: 'rulesetDmgBludgeoning',
  acid: 'rulesetDmgAcid',
  cold: 'rulesetDmgCold',
  fire: 'rulesetDmgFire',
  force: 'rulesetDmgForce',
  lightning: 'rulesetDmgLightning',
  necrotic: 'rulesetDmgNecrotic',
  poison: 'rulesetDmgPoison',
  psychic: 'rulesetDmgPsychic',
  radiant: 'rulesetDmgRadiant',
  thunder: 'rulesetDmgThunder',
  opportunity_attack: 'rulesetTermOpportunityAttack',
  attack: 'combatAttackBtn',
  spell_attack: 'rulesetTermSpellAttack',
  saving_throw: 'rulesetTermSavingThrow',
  death_save: 'combatDeathSave',
  concentration: 'rulesetTermConcentration',
  dodging: 'combatDodge',
  disengaged: 'combatDisengage',
  unconscious: 'rulesetTermUnconscious',
  dead: 'rulesetTermDead',
  shield: 'rulesetTermShield',
  hit_reaction_spell: 'rulesetTermHitReactionSpell',
  legendary_resistance: 'combatDecisionLegendaryResistanceTitle',
  celestial: 'combatCreatureTypeCelestial',
  fey: 'combatCreatureTypeFey',
  fiend: 'combatCreatureTypeFiend',
}

export function localizeCombatTerm(
  value: unknown,
  t: (key: string, params?: Record<string, unknown>) => string,
): string {
  const raw = String(value || '')
  const key = raw.trim().toLowerCase().replace(/[\s-]+/g, '_')
  const i18nKey = TERM_KEYS[key]
  return i18nKey ? t(i18nKey) : raw.replaceAll('_', ' ')
}

const SPELL_BLOCKED_REASON_KEYS: Record<string, string> = {
  requires_after_damage: 'combatSpellBlockedRequiresAfterDamage',
  not_your_turn: 'combatSpellBlockedNotYourTurn',
  not_automated: 'combatSpellBlockedNotAutomated',
  requires_melee_hit: 'combatSpellBlockedRequiresMeleeHit',
  finish_melee_hit: 'combatSpellBlockedFinishMeleeHit',
  action_spent: 'combatSpellBlockedActionSpent',
  slot_already_spent: 'combatSpellBlockedSlotAlreadySpent',
  no_spell_slot: 'combatSpellBlockedNoSpellSlot',
  requires_being_hit: 'combatSpellBlockedRequiresBeingHit',
  raging: 'combatSpellBlockedRaging',
  long_rest_required: 'combatSpellBlockedLongRestRequired',
  requires_dim_light: 'combatSpellBlockedRequiresDimLight',
  light_unknown: 'combatSpellBlockedLightUnknown',
  usage_spent: 'combatSpellBlockedUsageSpent',
  missing_save_dc: 'combatSpellBlockedMissingSaveDc',
  missing_attack_bonus: 'combatSpellBlockedMissingAttackBonus',
  invalid_slot_level: 'combatSpellBlockedInvalidSlotLevel',
  bonus_action_spent: 'combatSpellBlockedBonusActionSpent',
}

/** Localizes the server's unavailable-spell reason key, leaving unknown text as sent. */
export function formatSpellBlockedReason(
  reason: unknown,
  t: (key: string, params?: Record<string, unknown>) => string,
): string {
  const raw = String(reason || '')
  const key = SPELL_BLOCKED_REASON_KEYS[raw]
  return key ? t(key) : raw
}

/** Closed server blocked reasons for legendary option rows. */
const LEGENDARY_BLOCKED_REASON_KEYS: Record<string, string> = {
  not_automated: 'combatLegendaryBlockedNotAutomated',
  option_spent: 'combatLegendaryBlockedOptionSpent',
  insufficient_uses: 'combatLegendaryBlockedInsufficientUses',
  no_legal_target: 'combatLegendaryBlockedNoLegalTarget',
  missing_save_dc: 'combatLegendaryBlockedMissingSaveDc',
  missing_attack_bonus: 'combatLegendaryBlockedMissingAttackBonus',
}

export function formatLegendaryBlockedReason(
  reason: unknown,
  t: (key: string, params?: Record<string, unknown>) => string,
): string {
  const raw = String(reason || '')
  const key = LEGENDARY_BLOCKED_REASON_KEYS[raw]
  return key ? t(key) : raw
}

export function actorConditionKeys(raw: unknown): string[] {
  if (!raw) return []
  if (Array.isArray(raw)) {
    return raw
      .map((item) => {
        if (typeof item === 'string') return item.trim()
        if (item && typeof item === 'object') {
          const rec = item as Record<string, unknown>
          return String(rec.label || rec.name || rec.condition || rec.id || '').trim()
        }
        return ''
      })
      .filter(Boolean)
  }
  if (typeof raw === 'object') {
    return Object.entries(raw as Record<string, unknown>)
      .filter(([, val]) => val !== false && val !== null && val !== undefined)
      .map(([key, val]) => {
        if (val && typeof val === 'object') {
          const rec = val as Record<string, unknown>
          const label = String(rec.label || rec.name || '').trim()
          if (label) return label
        }
        return key.trim()
      })
      .filter(Boolean)
  }
  return []
}

const EVENT_TYPE_KEYS: Record<string, string> = {
  'turn.advanced': 'combatEvtTurnAdvanced',
  'position.changed': 'combatEvtPositionChanged',
  'condition.applied': 'combatEvtConditionApplied',
  'condition.removed': 'combatEvtConditionRemoved',
  'resource.changed': 'combatEvtResourceChanged',
  'check.resolved': 'combatEvtCheckResolved',
  'attack.resolved': 'combatEvtAttackResolved',
  'damage.applied': 'combatEvtDamageApplied',
  'healing.applied': 'combatEvtHealingApplied',
  'spell.cast': 'combatEvtSpellCast',
  'combat.started': 'combatEvtStarted',
  'combat.ended': 'combatEvtEnded',
}

/** Label key for the server's `resistance` source tag on a damage event. */
export function defenseLabelKey(resistance: unknown): string | null {
  const raw = String(resistance || '').trim()
  if (!raw) return null
  if (raw.startsWith('statblock:immune') || raw.startsWith('item_immunity:')) return 'defenseImmune'
  if (raw.startsWith('statblock:vulnerable')) return 'defenseVulnerable'
  return 'defenseResisted'
}

export function formatCombatEventSummary(
  ev: JsonRecord,
  t: (key: string, params?: Record<string, unknown>) => string,
): string {
  const direct = String(ev.summary || ev.message || '').trim()
  if (direct) return direct
  const rawType = String(ev.type || '').trim()
  const normalized = rawType.replace(/^[a-z0-9_]+\.(?=[a-z_]+\.[a-z_]+$)/i, '')
  const key = EVENT_TYPE_KEYS[normalized] || EVENT_TYPE_KEYS[rawType]
  const base = key ? t(key) : rawType.replace(/^dnd2024\./i, '').replaceAll(/[._]/g, ' ')
  const details: string[] = []
  if (ev.condition) details.push(localizeCombatTerm(ev.condition, t))
  if (ev.to_position !== undefined) details.push(`${ev.to_position} ${t('combatFeetUnit')}`)
  else if (ev.position !== undefined) details.push(`${ev.position} ${t('combatFeetUnit')}`)
  const damageAmount = ev.damage !== undefined && typeof ev.damage !== 'object'
    ? ev.damage
    : normalized === 'resource.changed' && ev.resource === 'hp' && Number(ev.delta || 0) < 0
      ? (ev.amount !== undefined ? ev.amount : Math.abs(Number(ev.delta)))
      : ev.amount !== undefined && normalized.includes('damage')
        ? ev.amount
        : undefined
  if (damageAmount !== undefined) details.push(`-${damageAmount} HP`)
  if (ev.total !== undefined && normalized === 'check.resolved') details.push(String(ev.total))
  const defenseKey = damageAmount !== undefined ? defenseLabelKey(ev.resistance) : null
  if (defenseKey) details.push(t(defenseKey))
  return details.length ? `${base} · ${details.join(' · ')}` : base
}

export function formatCombatError(
  cause: unknown,
  t: (key: string, params?: Record<string, unknown>) => string,
): string {
  const message = cause instanceof Error ? cause.message : String(cause)
  const outOfRange = message.match(/target is out of range \((\d+) > (\d+) feet\)/i)
  if (outOfRange) {
    return t('combatErrOutOfRange', { distance: outOfRange[1], max: outOfRange[2] })
  }
  const originOutOfRange = message.match(/area_origin is (\d+) ft away; the spell reaches (\d+) ft/i)
  if (originOutOfRange) {
    return t('combatErrOriginOutOfRange', { distance: originOutOfRange[1], max: originOutOfRange[2] })
  }
  if (/area_origin .* outside the board/i.test(message)) return t('combatErrOriginOutside')
  if (/a dead actor cannot act/i.test(message)) return t('combatErrDeadActor')
  if (/not your turn|not this actor's turn|requested actor is not the current actor/i.test(message)) {
    return t('combatErrNotYourTurn')
  }
  if (/already been spent|action is not available/i.test(message)) return t('combatErrActionSpent')
  if (/state version|stale|expected_version/i.test(message)) return t('combatErrStaleVersion')
  if (/resolve the (melee hit spell|hit trigger) decision first/i.test(message)) {
    return t('combatErrResolveHitFirst')
  }
  if (/resolve the pending check window first/i.test(message)) return t('combatErrResolveWindowFirst')
  // S0-MV S3 / S3-FE teleport messages (exact server wording, parameters refilled).
  if (/grid move needs target_cell/i.test(message)) return t('combatErrGridNeedsCell')
  if (/teleport target is the current cell/i.test(message)) return t('combatErrTeleportCurrentCell')
  const teleportRange = message.match(/teleport target is (\d+) feet away, range is (\d+)/i)
  if (teleportRange) return t('combatErrTeleportOutOfRange', { distance: teleportRange[1], max: teleportRange[2] })
  if (/another creature occupies that cell/i.test(message)) return t('combatErrTeleportOccupied')
  if (/teleport distance must be a non-zero integer/i.test(message)) return t('combatErrTeleportDistanceInteger')
  if (/teleport distance exceeds the spell range/i.test(message)) return t('combatErrTeleportDistanceRange')
  const withinCaster = message.match(/teleport passenger must be within (\d+) feet of the caster/i)
  if (withinCaster) return t('combatErrTeleportPassengerFar', { range: withinCaster[1] })
  if (/teleport passenger must arrive within range of the destination/i.test(message)) return t('combatErrTeleportPassengerArrival')
  const maxPassengers = message.match(/this teleport carries at most (\d+) creature\(s\)/i)
  if (maxPassengers) return t('combatErrTeleportMaxPassengers', { count: maxPassengers[1] })
  if (/only a willing allied creature can travel with a teleport/i.test(message)) return t('combatErrTeleportWillingAlly')
  if (/a dead creature cannot travel as a passenger/i.test(message)) return t('combatErrTeleportDeadPassenger')
  if (/the caster cannot travel as a passenger/i.test(message)) return t('combatErrTeleportCasterPassenger')
  if (/a grid teleport passenger needs a target_cell/i.test(message)) return t('combatErrTeleportPassengerCell')
  if (/a teleport passenger target_cell is grid only/i.test(message)) return t('combatErrTeleportPassengerCellGrid')
  if (/teleport passenger is listed twice/i.test(message)) return t('combatErrTeleportPassengerDuplicate')
  if (/teleport passenger needs an actor_id/i.test(message)) return t('combatErrTeleportPassengerMissingId')
  if (/teleport passenger must be an object/i.test(message)) return t('combatErrTeleportPassengerObject')
  if (/teleport passengers must be a list/i.test(message)) return t('combatErrTeleportPassengersList')
  if (/teleport passenger has unknown field/i.test(message)) return t('combatErrTeleportPassengerUnknownField')
  if (/this teleport does not carry passengers/i.test(message)) return t('combatErrTeleportNoPassengers')
  if (/teleport passengers is not valid for this spell/i.test(message)) return t('combatErrTeleportInvalidPassengers')
  if (/teleport distance is not valid for this spell/i.test(message)) return t('combatErrTeleportInvalidDistance')
  if (/teleport (passenger|distance|target)/i.test(message)) return t('combatErrTeleportInvalid')
  return message
}
