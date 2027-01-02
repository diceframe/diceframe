import { battleDistance, type BattleToken } from './battleView'
import { localizeCombatTerm } from './combatSupport'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatWeapon,
  RulesetFamiliarAttack,
} from '@/features/rulesets/contracts/playContract'

export type CombatDockTab =
  | 'attack'
  | 'spell'
  | 'move'
  | 'item'
  | 'feature'
  | 'special'
  | 'enemy_spellcasting'

export type CombatActionCardCost =
  | 'action'
  | 'bonus_action'
  | 'reaction'
  | 'movement'
  | 'free'

export type CombatActionCardTone =
  | 'attack'
  | 'spell'
  | 'move'
  | 'item'
  | 'feature'
  | 'special'
  | 'basic'
  | 'urgent'
  | 'end'

export type CombatActionCardKind =
  | 'weapon_attack'
  | 'light_attack'
  | 'cleave'
  | 'familiar_attack'
  | 'simple'
  | 'move'
  | 'group_spells'
  | 'group_enemy_spells'
  | 'group_items'
  | 'group_features'
  | 'group_special'
  | 'group_basic'
  | 'end_turn'

export type CombatActionCardIcon =
  | 'swords'
  | 'sparkles'
  | 'wand'
  | 'footprints'
  | 'backpack'
  | 'shield'
  | 'heart'
  | 'arrow_up'
  | 'wind'
  | 'eye_off'
  | 'escape'
  | 'flag'
  | 'zap'
  | 'flame'

export interface CombatActionCard {
  id: string
  kind: CombatActionCardKind
  title: string
  subtitle?: string
  hitBonusText?: string
  categoryLabel?: string
  cost: CombatActionCardCost
  tone: CombatActionCardTone
  icon: CombatActionCardIcon
  urgent: boolean
  isGroup: boolean
  badge?: string
  rangeText?: string
  summary: string
  count?: number
  disabled: boolean
  disabledReason?: string
  action?: RulesetCombatAction
  weapon?: RulesetCombatWeapon
  familiarAttack?: RulesetFamiliarAttack
  groupActions?: RulesetCombatAction[]
  dockTab?: CombatDockTab
}

export interface WeaponAimPreview {
  distanceFt: number
  normalFt: number
  maxFt: number
  status: 'in_range' | 'long_range' | 'out_of_range'
  usable: boolean
  disadvantage: boolean
}

export type CombatTranslateFn = (key: string, params?: Record<string, unknown>) => string

export interface BuildCombatActionCardsInput {
  actions: RulesetCombatAction[]
  economy?: { action?: boolean; bonus_action?: boolean; reaction?: boolean; movement?: number }
  currentActor: RulesetCombatActor | null
  tokens: BattleToken[]
  distanceToTarget: number
  t: CombatTranslateFn
}

export const BASIC_FOLD_THRESHOLD = 8
export const SPELL_FOLD_MIN = 3

export function normalizeCardCost(raw?: string): CombatActionCardCost {
  if (raw === 'bonus_action') return 'bonus_action'
  if (raw === 'reaction') return 'reaction'
  if (raw === 'movement') return 'movement'
  if (raw === 'free' || raw === 'none') return 'free'
  return 'action'
}

export function formatWeaponDamage(raw: unknown, t: CombatTranslateFn): string {
  if (!raw) return ''
  if (typeof raw === 'string' || typeof raw === 'number') return String(raw)
  if (Array.isArray(raw)) {
    return raw.map(item => formatWeaponDamage(item, t)).filter(Boolean).join(' + ')
  }
  if (typeof raw === 'object') {
    const rec = raw as Record<string, unknown>
    const dice = String(rec.dice || rec.formula || rec.expr || rec.expression || rec.amount || '').trim()
    const dtype = String(rec.damage_type || rec.type || '').trim()
    return [dice, dtype ? localizeCombatTerm(dtype, t) : ''].filter(Boolean).join(' ')
  }
  return ''
}

export function computeWeaponAimPreview(
  weapon: RulesetCombatWeapon | null | undefined,
  distanceFt: number,
): WeaponAimPreview | null {
  if (!weapon) return null
  const normalFt = Math.max(0, Number(weapon.thrown_range ?? weapon.range ?? 5))
  const maxFt = Math.max(normalFt, Number(weapon.long_range ?? normalFt))
  const safeDist = Number.isFinite(distanceFt) ? Math.max(0, distanceFt) : 0
  if (safeDist > maxFt) {
    return { distanceFt: safeDist, normalFt, maxFt, status: 'out_of_range', usable: false, disadvantage: false }
  }
  if (safeDist > normalFt) {
    return { distanceFt: safeDist, normalFt, maxFt, status: 'long_range', usable: true, disadvantage: true }
  }
  return { distanceFt: safeDist, normalFt, maxFt, status: 'in_range', usable: true, disadvantage: false }
}

export function computeActorDistanceFt(
  currentActor: RulesetCombatActor | null,
  tokens: BattleToken[],
  targetId: string,
  cellSize = 5,
): number {
  if (!targetId) return 0
  const fromToken = currentActor
    ? tokens.find(tok => tok.id === currentActor.actor_id)
    : tokens.find(tok => tok.isCurrent)
  const toToken = tokens.find(tok => tok.id === targetId)
  if (!fromToken || !toToken) return 0
  return battleDistance(fromToken.coord, toToken.coord, cellSize)
}

export function weaponRangeBadge(weapon: RulesetCombatWeapon, t: CombatTranslateFn): string {
  const normal = Number(weapon.thrown_range ?? weapon.range ?? 5)
  const max = Number(weapon.long_range ?? normal)
  const unit = t('combatFeetUnit')
  return max > normal ? `${normal}/${max} ${unit}` : `${normal} ${unit}`
}

export function cardForDockTab(
  cards: CombatActionCard[],
  tab: CombatDockTab,
): CombatActionCard | null {
  return cards.find(card => card.dockTab === tab) || null
}
