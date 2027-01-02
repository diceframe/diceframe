import { localizeCombatTerm } from './combatSupport'
import type { RulesetCombatAction } from '@/features/rulesets/contracts/playContract'
import {
  BASIC_FOLD_THRESHOLD,
  SPELL_FOLD_MIN,
  formatWeaponDamage,
  normalizeCardCost,
  weaponRangeBadge,
  type BuildCombatActionCardsInput,
  type CombatActionCard,
  type CombatActionCardIcon,
  type CombatActionCardTone,
  type CombatTranslateFn,
} from './combatActionCardTypes'

export * from './combatActionCardTypes'

const CATEGORY_LABEL_KEYS: Record<CombatActionCardTone, string> = {
  attack: 'combatHandCategoryAttack',
  spell: 'combatHandCategorySpell',
  move: 'combatHandCategoryMove',
  item: 'combatHandCategoryItem',
  feature: 'combatHandCategoryFeature',
  special: 'combatHandCategorySpecial',
  basic: 'combatHandCategoryBasic',
  urgent: 'combatHandCategoryUrgent',
  end: 'combatHandCategoryEnd',
}

function formatHitBonusText(rawBonus: unknown, t: CombatTranslateFn): string | undefined {
  if (rawBonus === undefined || rawBonus === null || rawBonus === '') return undefined
  const num = Number(rawBonus)
  if (!Number.isFinite(num)) return undefined
  const bonus = `${num >= 0 ? '+' : ''}${num}`
  return t('combatHandHitBonus', { bonus })
}

const URGENT_SIMPLE_TYPES = new Set(['death_save', 'stand_up'])
const URGENT_SPECIAL_TYPES = new Set(['escape', 'detach', 'swallow_escape'])
const BASIC_ACTION_TYPES = new Set(['dash', 'dodge', 'disengage', 'hide'])
const GROUPABLE_SPECIAL_TYPES = new Set([
  'swallow', 'stabilize', 'land_aid', 'multiattack', 'save_action', 'form.change',
])

function actionLabelForSimple(row: RulesetCombatAction, t: CombatTranslateFn): {
  title: string
  icon: CombatActionCardIcon
  subtitle?: string
  summary: string
} {
  const type = String(row.type || '')
  if (type === 'dash') return { title: t('combatDash'), icon: 'wind', summary: t('combatHandDashHint') }
  if (type === 'dodge') return { title: t('combatDodge'), icon: 'shield', summary: t('combatHandDodgeHint') }
  if (type === 'disengage') return { title: t('combatDisengage'), icon: 'footprints', summary: t('combatHandDisengageHint') }
  if (type === 'hide') return { title: t('combatHide'), icon: 'eye_off', summary: t('combatHandHideHint') }
  if (type === 'death_save') return { title: t('combatDeathSave'), icon: 'heart', summary: t('combatHandDeathSaveHint') }
  if (type === 'stand_up') {
    const ft = Number(row.movement_cost || 0)
    return { title: t('combatStandUp'), icon: 'arrow_up', subtitle: ft > 0 ? `${ft} ${t('combatFeetUnit')}` : undefined, summary: t('combatHandStandUpHint') }
  }
  if (type === 'escape') {
    const cond = row.condition ? localizeCombatTerm(row.condition, t) : ''
    return { title: cond ? `${t('combatEscape')} (${cond})` : t('combatEscape'), icon: 'escape', subtitle: row.escape_dc ? `DC ${row.escape_dc}` : undefined, summary: t('combatHandEscapeHint') }
  }
  if (type === 'detach') {
    const ft = Number(row.movement_cost || 0)
    return { title: t('combatDetach'), icon: 'escape', subtitle: ft > 0 ? `${ft} ${t('combatFeetUnit')}` : undefined, summary: t('combatHandDetachHint') }
  }
  if (type === 'swallow_escape') return { title: t('combatSwallowEscape'), icon: 'escape', summary: t('combatHandSwallowEscapeHint') }
  return { title: String(row.label || row.name || type), icon: 'sparkles', summary: '' }
}

function summarizeSpellSlots(action: RulesetCombatAction, t: CombatTranslateFn): string {
  const levels = new Set<number>()
  for (const spell of action.spells || []) {
    for (const lv of spell.available_slot_levels || []) {
      if (Number(lv) > 0) levels.add(Number(lv))
    }
  }
  if (!levels.size) {
    const hasCantrip = (action.spells || []).some(s => (s.level ?? 0) === 0 || (s.available_slot_levels || []).includes(0))
    return hasCantrip ? t('combatHandCantripsOnly') : t('combatSpellLabel')
  }
  const sorted = [...levels].sort((a, b) => a - b)
  return t('combatHandSlotSummary', { levels: sorted.map(lv => `L${lv}`).join('/') })
}

function groupDisabledState(rows: RulesetCombatAction[], t: CombatTranslateFn): { disabled: boolean; reason?: string } {
  if (!rows.length) return { disabled: true }
  if (rows.some(row => row.available !== false)) return { disabled: false }
  const reasons = [...new Set(rows.map(r => String(r.unavailable_reason || '').trim()).filter(Boolean))]
  return { disabled: true, reason: reasons.length === 1 ? reasons[0] : t('combatHandGroupUnavailable') }
}

function buildWeaponAttackCards(row: RulesetCombatAction, t: CombatTranslateFn): CombatActionCard[] {
  const unavailable = row.available === false
  const reason = row.unavailable_reason ? String(row.unavailable_reason) : undefined
  const weapons = Array.isArray(row.weapons) ? row.weapons : []
  return weapons.map((weapon, wIdx) => {
    const key = String(weapon.weapon_ref || weapon.id || wIdx)
    const dmg = formatWeaponDamage(weapon.damage, t)
    const hitBonusText = formatHitBonusText(weapon.attack_bonus, t)
    const twoHanded = weapon.damage_two_handed
      ? `${t('combatTwoHanded')} ${formatWeaponDamage(weapon.damage_two_handed, t)}`
      : ''
    const rangeText = weaponRangeBadge(weapon, t)
    return {
      id: `weapon:${key}`,
      kind: 'weapon_attack',
      title: weapon.name || t('combatAttackBtn'),
      subtitle: dmg || undefined,
      hitBonusText,
      cost: normalizeCardCost(row.cost),
      tone: 'attack',
      icon: 'swords',
      urgent: false,
      isGroup: false,
      badge: rangeText,
      rangeText,
      summary: unavailable && reason ? reason : (twoHanded || (weapon.unarmed ? t('combatUnarmedOptionTitle') : t('combatHandAttackHint'))),
      disabled: unavailable,
      disabledReason: unavailable ? reason : undefined,
      action: row,
      weapon,
      dockTab: 'attack',
    }
  })
}

function buildFamiliarCards(row: RulesetCombatAction, t: CombatTranslateFn): CombatActionCard[] {
  const unavailable = row.available === false
  const reason = row.unavailable_reason ? String(row.unavailable_reason) : undefined
  const attacks = Array.isArray(row.attacks) ? row.attacks : []
  return attacks.map((atk, aIdx) => {
    const dmg = formatWeaponDamage(atk.damage, t)
    const hitBonusText = formatHitBonusText(atk.attack_bonus, t)
    const normal = Number(atk.range ?? 5)
    const max = Number(atk.long_range ?? normal)
    const unit = t('combatFeetUnit')
    const rangeText = max > normal ? `${normal}/${max} ${unit}` : `${normal} ${unit}`
    return {
      id: `familiar:${String(atk.id || aIdx)}`,
      kind: 'familiar_attack',
      title: row.familiar?.name ? `${row.familiar.name} · ${atk.name}` : atk.name,
      subtitle: dmg || undefined,
      hitBonusText,
      cost: normalizeCardCost(row.cost || 'reaction'),
      tone: 'attack',
      icon: 'sparkles',
      urgent: false,
      isGroup: false,
      badge: rangeText,
      rangeText,
      summary: unavailable && reason ? reason : t('combatFamiliarAttack'),
      disabled: unavailable,
      disabledReason: unavailable ? reason : undefined,
      action: row,
      familiarAttack: atk,
      dockTab: 'attack',
    }
  })
}

export function buildCombatActionCards(input: BuildCombatActionCardsInput): CombatActionCard[] {
  const { actions, economy, t } = input
  const urgentCards: CombatActionCard[] = []
  const weaponCards: CombatActionCard[] = []
  const moveCards: CombatActionCard[] = []
  const resourceCards: CombatActionCard[] = []
  const basicRows: RulesetCombatAction[] = []
  const specialRows: RulesetCombatAction[] = []
  const capabilityRows: RulesetCombatAction[] = []
  let endTurnCard: CombatActionCard | null = null

  for (const [idx, row] of actions.entries()) {
    const type = String(row.type || '')
    const unavailable = row.available === false
    const reason = row.unavailable_reason ? String(row.unavailable_reason) : undefined

    if (URGENT_SIMPLE_TYPES.has(type) || URGENT_SPECIAL_TYPES.has(type)) {
      const info = actionLabelForSimple(row, t)
      const isSpecialPanel = type === 'escape' && row.auto_escape !== true && Array.isArray(row.checks) && row.checks.length > 0
      urgentCards.push({
        id: `urgent:${type}:${String(row.action_id || row.condition || row.target_id || idx)}`,
        kind: isSpecialPanel ? 'group_special' : 'simple',
        title: info.title,
        subtitle: info.subtitle,
        cost: normalizeCardCost(row.cost),
        tone: 'urgent',
        icon: info.icon,
        urgent: true,
        isGroup: false,
        badge: t('combatHandUrgentBadge'),
        summary: unavailable && reason ? reason : info.summary,
        disabled: unavailable,
        disabledReason: unavailable ? reason : undefined,
        action: row,
        dockTab: isSpecialPanel ? 'special' : undefined,
      })
    } else if (type === 'attack') {
      weaponCards.push(...buildWeaponAttackCards(row, t))
    } else if (type === 'light_attack') {
      const weapon = row.weapons?.[0]
      const rangeText = weapon ? weaponRangeBadge(weapon, t) : undefined
      weaponCards.push({
        id: `light:${String(row.action_id || weapon?.weapon_ref || weapon?.id || idx)}`,
        kind: 'light_attack',
        title: weapon?.name ? `${t('combatLightExtraAttack')} · ${weapon.name}` : t('combatLightExtraAttack'),
        subtitle: weapon ? (formatWeaponDamage(weapon.damage, t) || undefined) : undefined,
        hitBonusText: weapon ? formatHitBonusText(weapon.attack_bonus, t) : undefined,
        cost: normalizeCardCost(row.cost || 'bonus_action'),
        tone: 'attack',
        icon: 'sparkles',
        urgent: false,
        isGroup: false,
        badge: rangeText,
        rangeText,
        summary: unavailable && reason ? reason : t('combatHandLightAttackHint'),
        disabled: unavailable,
        disabledReason: unavailable ? reason : undefined,
        action: row,
        weapon,
        dockTab: 'attack',
      })
    } else if (type === 'cleave') {
      const weapon = row.weapons?.[0]
      const rangeText = weapon ? weaponRangeBadge(weapon, t) : undefined
      weaponCards.push({
        id: `cleave:${String(row.cleave_from || idx)}`,
        kind: 'cleave',
        title: t('combatCleaveAttack'),
        subtitle: (weapon ? formatWeaponDamage(weapon.damage, t) : '') || weapon?.name || undefined,
        hitBonusText: weapon ? formatHitBonusText(weapon.attack_bonus, t) : undefined,
        cost: normalizeCardCost(row.cost || 'free'),
        tone: 'attack',
        icon: 'swords',
        urgent: false,
        isGroup: false,
        badge: rangeText,
        rangeText,
        summary: unavailable && reason ? reason : t('combatHandCleaveHint'),
        disabled: unavailable,
        disabledReason: unavailable ? reason : undefined,
        action: row,
        weapon,
        dockTab: 'attack',
      })
    } else if (type === 'familiar_attack') {
      weaponCards.push(...buildFamiliarCards(row, t))
    } else if (type === 'move') {
      const remaining = Number(row.movement_remaining ?? economy?.movement ?? 0)
      const ftLabel = `${remaining} ${t('combatFeetUnit')}`
      const noMove = unavailable || remaining <= 0
      moveCards.push({
        id: 'move',
        kind: 'move',
        title: t('combatMoveBtn'),
        subtitle: ftLabel,
        cost: 'movement',
        tone: 'move',
        icon: 'footprints',
        urgent: false,
        isGroup: false,
        badge: ftLabel,
        summary: noMove ? (reason || t('combatHandNoMovement')) : t('combatHandMoveHint'),
        disabled: noMove,
        disabledReason: noMove ? (reason || t('combatHandNoMovement')) : undefined,
        action: row,
        dockTab: 'move',
      })
    } else if (type === 'cast_spell') {
      const count = Array.isArray(row.spells) ? row.spells.length : 0
      resourceCards.push({
        id: 'group:spells',
        kind: 'group_spells',
        title: t('combatHandSpellsGroup'),
        subtitle: summarizeSpellSlots(row, t),
        cost: 'action',
        tone: 'spell',
        icon: 'wand',
        urgent: false,
        isGroup: count >= SPELL_FOLD_MIN,
        badge: String(count),
        count,
        summary: unavailable && reason ? reason : t('combatHandSpellCount', { count }),
        disabled: unavailable || (count === 0 && !(row.unavailable_spells || []).length),
        disabledReason: unavailable ? reason : undefined,
        action: row,
        dockTab: 'spell',
      })
    } else if (type === 'spellcasting') {
      const count = Array.isArray(row.spells) ? row.spells.length : 0
      resourceCards.push({
        id: 'group:enemy_spells',
        kind: 'group_enemy_spells',
        title: t('combatEnemySpellcastingLabel'),
        subtitle: row.save_dc ? `DC ${row.save_dc}` : t('combatEnemySpellcastingLabel'),
        cost: normalizeCardCost(row.cost),
        tone: 'spell',
        icon: 'flame',
        urgent: false,
        isGroup: count > 1,
        badge: String(count),
        count,
        summary: unavailable && reason ? reason : t('combatHandSpellCount', { count }),
        disabled: unavailable,
        disabledReason: unavailable ? reason : undefined,
        action: row,
        dockTab: 'enemy_spellcasting',
      })
    } else if (type === 'activate_item' && Array.isArray(row.items) && row.items.length) {
      resourceCards.push({
        id: 'group:items',
        kind: 'group_items',
        title: t('combatItemTab'),
        subtitle: t('combatHandItemCount', { count: row.items.length }),
        cost: normalizeCardCost(row.cost),
        tone: 'item',
        icon: 'backpack',
        urgent: false,
        isGroup: row.items.length > 1,
        badge: String(row.items.length),
        count: row.items.length,
        summary: unavailable && reason ? reason : t('combatHandItemsHint'),
        disabled: unavailable,
        disabledReason: unavailable ? reason : undefined,
        action: row,
        dockTab: 'item',
      })
    } else if (type === 'class_capability' || type === 'capability') {
      capabilityRows.push(row)
    } else if (BASIC_ACTION_TYPES.has(type)) {
      basicRows.push(row)
    } else if (GROUPABLE_SPECIAL_TYPES.has(type)) {
      specialRows.push(row)
    } else if (type === 'end_turn') {
      endTurnCard = {
        id: 'end_turn',
        kind: 'end_turn',
        title: t('combatEndTurn'),
        cost: 'free',
        tone: 'end',
        icon: 'flag',
        urgent: false,
        isGroup: false,
        summary: t('combatHandEndTurnHint'),
        disabled: unavailable,
        disabledReason: unavailable ? reason : undefined,
        action: row,
      }
    }
  }

  if (capabilityRows.length) {
    const state = groupDisabledState(capabilityRows, t)
    resourceCards.push({
      id: 'group:features',
      kind: 'group_features',
      title: t('combatHandFeaturesGroup'),
      subtitle: t('combatHandFeatureCount', { count: capabilityRows.length }),
      cost: normalizeCardCost(capabilityRows[0]?.cost),
      tone: 'feature',
      icon: 'sparkles',
      urgent: false,
      isGroup: capabilityRows.length > 1,
      badge: String(capabilityRows.length),
      count: capabilityRows.length,
      summary: state.disabled && state.reason ? state.reason : t('combatHandFeaturesHint'),
      disabled: state.disabled,
      disabledReason: state.reason,
      groupActions: capabilityRows,
      dockTab: 'feature',
    })
  }

  if (specialRows.length) {
    const state = groupDisabledState(specialRows, t)
    resourceCards.push({
      id: 'group:special',
      kind: 'group_special',
      title: t('combatSpecialActionsTab'),
      subtitle: t('combatHandActionCount', { count: specialRows.length }),
      cost: normalizeCardCost(specialRows[0]?.cost),
      tone: 'special',
      icon: 'zap',
      urgent: false,
      isGroup: specialRows.length > 1,
      badge: String(specialRows.length),
      count: specialRows.length,
      summary: state.disabled && state.reason ? state.reason : t('combatHandSpecialHint'),
      disabled: state.disabled,
      disabledReason: state.reason,
      groupActions: specialRows,
      dockTab: 'special',
    })
  }

  const preBasicCount = urgentCards.length + weaponCards.length + moveCards.length + resourceCards.length + (endTurnCard ? 1 : 0)
  const shouldFoldBasic = preBasicCount + basicRows.length > BASIC_FOLD_THRESHOLD && basicRows.length > 1
  const basicCards: CombatActionCard[] = shouldFoldBasic
    ? (() => {
        const state = groupDisabledState(basicRows, t)
        return [{
          id: 'group:basic',
          kind: 'group_basic',
          title: t('combatHandBasicGroup'),
          subtitle: t('combatHandActionCount', { count: basicRows.length }),
          cost: 'action',
          tone: 'basic',
          icon: 'shield',
          urgent: false,
          isGroup: true,
          badge: String(basicRows.length),
          count: basicRows.length,
          summary: state.disabled && state.reason ? state.reason : t('combatHandBasicHint'),
          disabled: state.disabled,
          disabledReason: state.reason,
          groupActions: basicRows,
        }]
      })()
    : basicRows.map((row, idx) => {
        const info = actionLabelForSimple(row, t)
        const unavailable = row.available === false
        const reason = row.unavailable_reason ? String(row.unavailable_reason) : undefined
        return {
          id: `basic:${String(row.type)}:${String(row.action_id || row.cost || idx)}`,
          kind: 'simple',
          title: info.title,
          subtitle: info.subtitle,
          cost: normalizeCardCost(row.cost),
          tone: 'basic',
          icon: info.icon,
          urgent: false,
          isGroup: false,
          summary: unavailable && reason ? reason : info.summary,
          disabled: unavailable,
          disabledReason: unavailable ? reason : undefined,
          action: row,
        }
      })

  const ordered = [
    ...urgentCards,
    ...weaponCards,
    ...moveCards,
    ...resourceCards,
    ...basicCards,
    ...(endTurnCard ? [endTurnCard] : []),
  ]
  return ordered.map(card => ({
    ...card,
    categoryLabel: card.categoryLabel || t(CATEGORY_LABEL_KEYS[card.tone]),
  }))
}
