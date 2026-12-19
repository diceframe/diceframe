// Pure helpers shared by the combat panel and its encounter-prep section.

import type { JsonObject, RulesetActivatableItem } from '@/api/types'

// A wand's `creature` target asks for any creature inside the spell's own range;
// `ally` asks for a party member within touch.  Both must send a target_id: the
// server falls back to the caster when none arrives, which would make a wand of
// magic missiles shoot its owner.
export function itemTakesTarget(
  item: { target?: string } | null | undefined,
): boolean {
  return item?.target === 'ally' || item?.target === 'creature'
}

// One dock row carries one target list, so `ally` items narrow it back to the
// party -- a healing potion must never offer an enemy as a choice.
export function itemTargetsFor<T extends { side?: string }>(
  targets: T[] | null | undefined, item: { target?: string } | null | undefined,
): T[] {
  const all = targets || []
  return item?.target === 'creature' ? all : all.filter(target => target.side === 'party')
}

/** Item activation option key and payload ref; addressed targets stay distinct. */
export function itemDockRef(item: RulesetActivatableItem | null | undefined): string {
  return String(item?.item_target || item?.item_ref || '')
}

/** Whether an item's dock row has everything its declared target needs. */
export function itemTargetReady(
  item: RulesetActivatableItem | null | undefined, targetId: string,
): boolean {
  return Boolean(item && (!itemTakesTarget(item) || targetId))
}

/** Out-of-combat item payload; the target rule matches the combat dock's. */
export function explorationItemPayload(
  item: RulesetActivatableItem | null | undefined, actorId: unknown,
  itemRef: string, targetId: string,
): JsonObject | null {
  if (!itemTargetReady(item, targetId)) return null
  const takesTarget = itemTakesTarget(item)
  return {
    type: 'exploration.activate_item', actor_id: String(actorId || ''),
    item_ref: itemRef, ...(takesTarget ? { target_id: targetId } : {}),
  }
}

export type ItemSpellRow = {
  spell: string
  name?: string
  charge_cost: number
  // Only present when the item sells this spell at a chosen level: a staff of
  // healing lists cure wounds four times, one price per level.  A single-tier
  // spell has no level here, so the selector cannot invent one.
  slot_level?: number
}

// The selection is (spell, tier), not a spell id: two rows can name the same
// spell, and picking the wrong one silently undercharges the item.
export function itemSpellKey(row: { spell: string; slot_level?: number }): string {
  return `${row.spell}@${row.slot_level ?? 0}`
}

// Which spells this item can cast *right now*: the server already dropped the
// ones without automation or an item-placeable origin (counted in
// `spells_pending`) and the ones this many charges cannot pay for (not
// pending -- that is "out of charges right now", not "not implemented").
export function itemSpells(
  item: { spells?: ItemSpellRow[] } | null | undefined,
): ItemSpellRow[] {
  return item?.spells || []
}

export function itemSpellFor(
  item: { spells?: ItemSpellRow[] } | null | undefined, ref: string | null | undefined,
): ItemSpellRow | null {
  return itemSpells(item).find(row => itemSpellKey(row) === ref) || null
}

// Whether the dock may stage this item right now: an item whose target matters
// must have one, and an item that sells spells must have picked a row.  Lives
// here rather than in the panel so the two engines' "can I use this" question
// has one answer -- `itemActivationPayload` enforces the same two rules, and a
// panel that judged them separately would light the button for a wand with no
// target chosen.
export function itemReadyToStage(
  item: { target?: string; spells?: ItemSpellRow[] } | null | undefined,
  targetId: string | null | undefined, spellRef: string | null | undefined,
): boolean {
  if (!item) return false
  if (itemTakesTarget(item) && !targetId) return false
  return !itemSpells(item).length || Boolean(itemSpellFor(item, spellRef))
}

// The payload both engines expect.  `spell` is only sent when there is one: a
// potion that received `spell` would look like it could choose, and the server
// refuses that on purpose.  `slot_level` goes with it for the same reason --
// the tier is what the price was quoted for.
export function itemActivationPayload(input: {
  type: string
  actorId: string
  itemRef: string
  needsTarget: boolean
  targetId?: string | null
  spell?: string | null
  slotLevel?: number | null
}): Record<string, unknown> | null {
  if (!input.itemRef) return null
  if (input.needsTarget && !input.targetId) return null
  const payload: Record<string, unknown> = {
    type: input.type, actor_id: input.actorId, item_ref: input.itemRef,
  }
  if (input.spell) payload.spell = input.spell
  if (input.slotLevel) payload.slot_level = input.slotLevel
  if (input.needsTarget && input.targetId) payload.target_id = input.targetId
  return payload
}

export function localizedTerm(value: unknown, locale: string): string {
  const raw = String(value || '')
  const key = raw.trim().toLowerCase().replace(/[\s-]+/g, '_')
  const labels: Record<string, [string, string]> = {
    tutorial: ['教学', 'Tutorial'], standard: ['标准', 'Standard'], challenging: ['挑战', 'Challenging'], lethal: ['致命', 'Lethal'],
    action: ['动作', 'Action'], bonus_action: ['附赠动作', 'Bonus Action'], reaction: ['反应', 'Reaction'],
    slashing: ['挥砍', 'Slashing'], piercing: ['穿刺', 'Piercing'], bludgeoning: ['钝击', 'Bludgeoning'],
    acid: ['强酸', 'Acid'], cold: ['寒冷', 'Cold'], fire: ['火焰', 'Fire'], force: ['力场', 'Force'], lightning: ['闪电', 'Lightning'],
    necrotic: ['黯蚀', 'Necrotic'], poison: ['毒素', 'Poison'], psychic: ['心灵', 'Psychic'], radiant: ['光耀', 'Radiant'], thunder: ['雷鸣', 'Thunder'],
    opportunity_attack: ['借机攻击', 'Opportunity Attack'], attack: ['攻击检定', 'Attack'], spell_attack: ['法术攻击检定', 'Spell Attack'],
    saving_throw: ['豁免检定', 'Saving Throw'], death_save: ['死亡豁免', 'Death Save'], medicine: ['医药检定', 'Medicine Check'], concentration: ['专注检定', 'Concentration Check'],
    blessed: ['祝福', 'Blessed'], hexed: ['受诅咒', 'Hexed'], shield_of_faith: ['虔诚护盾', 'Shield of Faith'],
  dodging: ['闪避', 'Dodging'], disengaged: ['已脱离接战', 'Disengaged'], stable: ['伤势稳定', 'Stable'], unconscious: ['昏迷', 'Unconscious'],
    dead: ['死亡', 'Dead'], defeated: ['已击败', 'Defeated'], death_saves: ['死亡豁免记录', 'Death Saves'],
    slowed_10: ['速度降低 10 尺', 'Speed reduced by 10 ft'], next_attack_advantage: ['下次攻击有优势', 'Next attack has advantage'],
    next_attack_disadvantage: ['下次攻击有劣势', 'Next attack has disadvantage'], faerie_fire: ['妖火标记', 'Faerie Fire'],
    shield: ['护盾术（AC +5）', 'Shield (+5 AC)'], cannot_regain_hp: ['无法恢复生命', 'Cannot regain HP'],
    // IT-4c：抗性药水给的条件码带类型（`resistance_<damage_type>`），这里只做
    // 中英文；查不到时的回退是 `resistance fire`，不会崩也不会空白。
    resistance_fire: ['火焰抗性', 'Fire Resistance'],
    hit_reaction_spell: ['被命中反应', 'Reaction when hit'], reaction_defense: ['反应防御', 'Reaction defense'],
  }
  const pair = labels[key]
  return pair ? (locale.startsWith('zh') ? pair[0] : pair[1]) : raw.replaceAll('_', ' ')
}

export function friendlyCombatError(cause: unknown, locale: string): string {
  const message = cause instanceof Error ? cause.message : String(cause)
  if (!locale.startsWith('zh')) return message
  const outOfRange = message.match(/target is out of range \((\d+) > (\d+) feet\)/i)
  if (outOfRange) {
    return `目标距离为 ${outOfRange[1]} 尺，这个武器最远只能攻击 ${outOfRange[2]} 尺。请换远程武器，或先移动靠近。`
  }
  // 区域落点的射程按"落点所在的格"算（`spatial.require_area_placement`），
  // 所以这句话只说"多远 / 最远多少"，不复述几何。
  const originOutOfRange = message.match(/area_origin is (\d+) ft away; the spell reaches (\d+) ft/i)
  if (originOutOfRange) {
    return `落点距离 ${originOutOfRange[1]} 尺，这个法术最远 ${originOutOfRange[2]} 尺。请把落点挪近些。`
  }
  if (/area_origin .* outside the board/i.test(message)) {
    return '落点不在棋盘上，请点棋盘内的格子。'
  }
  if (/a dead actor cannot act/i.test(message)) return '角色已阵亡，复活后才能行动。'
  if (/not your turn|not this actor's turn|requested actor is not the current actor/i.test(message)) return '现在还没轮到这个角色。请等待当前行动者结束回合。'
  if (/already been spent|action is not available/i.test(message)) return '这个动作资源本回合已经用掉了。请选择仍可用的动作，或结束回合。'
  if (/state version|stale|expected_version/i.test(message)) return '战斗状态刚刚发生变化，界面已为你刷新。请按最新状态再试一次。'
  if (/resolve the (melee hit spell|hit trigger) decision first/i.test(message)) return '请先完成当前的命中触发选择，结算这次命中后再继续行动。'
  if (/resolve the pending check window first/i.test(message)) return '请先处理当前的检定或伤害窗口。'
  if (/this check window is not available|pending decision or option is invalid/i.test(message)) return '这个决策窗口已经失效，请刷新后按最新状态重试。'
  if (/this check window resource is already spent/i.test(message)) return '这次能力的资源已经消耗，请刷新后重试。'
  if (/this check window feature is not owned/i.test(message)) return '当前角色没有这个能力。'
  if (/the reaction is not available/i.test(message)) return '本回合的反应已经用掉了。'
  if (/only the window owner can resolve this check window/i.test(message)) return '这个窗口只能由被指定的玩家结算。'
  if (/lucky pool is empty/i.test(message)) return '幸运点已经用完，无法再声明幸运优势。'
  if (/overchannel is required to maximize damage/i.test(message)) return '当前法术或角色没有伤害最大化资格。'
  if (/overchannel only applies to Wizard spells/i.test(message)) return '超限导能只对法师法术生效。'
  if (/automatic combat turn exceeded the safety limit/i.test(message)) return '敌方自动回合未能正常结束，本次操作已安全回滚。请刷新战斗状态后重试。'
  // S0-MV S3 / S3-FE teleport messages (exact server wording, parameters refilled).
  if (/grid move needs target_cell/i.test(message)) return '请先在棋盘上选择传送落点。'
  if (/teleport target is the current cell/i.test(message)) return '传送目的地不能是当前所在的格子。'
  const teleportRange = message.match(/teleport target is (\d+) feet away, range is (\d+)/i)
  if (teleportRange) {
    return `目的地距离 ${teleportRange[1]} 尺，超出法术射程 ${teleportRange[2]} 尺。请选近一点的格子。`
  }
  if (/another creature occupies that cell/i.test(message)) return '这个格子已被其他生物占据，无法在那里落地。'
  if (/teleport distance must be a non-zero integer/i.test(message)) return '传送距离必须是非零整数。'
  if (/teleport distance exceeds the spell range/i.test(message)) return '传送距离超出了法术射程。'
  const withinCaster = message.match(/teleport passenger must be within (\d+) feet of the caster/i)
  if (withinCaster) return `同行者必须在施法者 ${withinCaster[1]} 尺范围内。`
  if (/teleport passenger must arrive within range of the destination/i.test(message)) return '同行者的落点必须在目的地附近。'
  const maxPassengers = message.match(/this teleport carries at most (\d+) creature\(s\)/i)
  if (maxPassengers) return `这个传送法术最多携带 ${maxPassengers[1]} 名同行者。`
  if (/only a willing allied creature can travel with a teleport/i.test(message)) return '只有愿意同行的盟友才能一起传送。'
  if (/a dead creature cannot travel as a passenger/i.test(message)) return '已死亡的生物不能作为同行者传送。'
  if (/the caster cannot travel as a passenger/i.test(message)) return '施法者不能把自己当作同行者。'
  if (/a grid teleport passenger needs a target_cell/i.test(message)) return '请为同行者选择落点格。'
  if (/a teleport passenger target_cell is grid only/i.test(message)) return '只有棋盘战斗才需要指定同行者落点。'
  if (/teleport passenger is listed twice/i.test(message)) return '同行者名单里有重复的角色。'
  if (/teleport passenger needs an actor_id/i.test(message)) return '同行者条目缺少角色标识。'
  if (/teleport passenger must be an object/i.test(message)) return '同行者条目格式无效。'
  if (/teleport passengers must be a list/i.test(message)) return '同行者参数格式无效。'
  if (/teleport passenger has unknown field/i.test(message)) return '同行者条目包含无法识别的字段。'
  if (/this teleport does not carry passengers/i.test(message)) return '这个传送法术不能携带同行者。'
  if (/teleport passengers is not valid for this spell/i.test(message)) return '这个法术不能携带同行者。'
  if (/teleport distance is not valid for this spell/i.test(message)) return '这个法术不能使用传送距离参数。'
  if (/teleport (passenger|distance|target)/i.test(message)) return '这次施法的传送参数无效。'
  return message
}

export function intentId(): string {
  return globalThis.crypto?.randomUUID?.() || `intent-${Date.now()}-${Math.random().toString(16).slice(2)}`
}
