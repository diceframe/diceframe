import type { JsonRecord } from '@/api/modules/rulesetGameplay'

export type Translate = (key: string, params?: Record<string, unknown>) => string

/** Loose structural slice of `MapData` the campaign card needs to display. */
export interface CampaignMapSummary {
  active_map?: { id?: string; name?: string } | null
  current_location_id?: string
  locations?: Array<{ id?: string; name?: string }>
}

export type CampaignLabelGroup =
  | 'tone' | 'difficulty' | 'rating' | 'pvp' | 'kind' | 'visibility'
  | 'status' | 'response' | 'chapter' | 'optionKey' | 'optionValue'

/**
 * Stable campaign codes are a wire contract; their copy lives in the locale
 * catalogs so the UI speaks the reader's language without changing payloads.
 */
const LABEL_KEYS: Record<CampaignLabelGroup, Record<string, string>> = {
  tone: {
    'Heroic adventure with room for humor': 'campaignToneHeroicHumor',
    'Heroic adventure': 'campaignToneHeroic',
    'Hopeful mystery': 'campaignToneHopefulMystery',
    'Dark fantasy with hard choices': 'campaignToneDarkFantasy',
    'Lighthearted exploration': 'campaignToneLighthearted',
  },
  difficulty: {
    story: 'campaignDifficultyStory',
    standard: 'campaignDifficultyStandard',
    challenging: 'campaignDifficultyChallenging',
    lethal: 'campaignDifficultyLethal',
  },
  rating: {
    family: 'campaignRatingFamily',
    teen: 'campaignRatingTeen',
    mature: 'campaignRatingMature',
  },
  pvp: {
    disabled: 'campaignPvpDisabled',
    consent: 'campaignPvpConsent',
    enabled: 'campaignPvpEnabled',
  },
  kind: {
    task: 'campaignKindTask',
    clue: 'campaignKindClue',
    fact: 'campaignKindFact',
    item: 'campaignKindItem',
    relationship: 'campaignKindRelationship',
  },
  visibility: {
    public: 'campaignVisPublic',
    gm: 'campaignVisGm',
  },
  status: {
    pending: 'campaignStatusPending',
    confirmed: 'campaignStatusConfirmed',
    rejected: 'campaignStatusRejected',
    active: 'campaignStatusActive',
    completed: 'campaignStatusCompleted',
  },
  response: {
    accept: 'campaignResponseAccept',
    request_changes: 'campaignResponseRequestChanges',
  },
  chapter: {
    missing_light: 'campaignChapterMissingLight',
    thorn_glade: 'campaignChapterThornGlade',
    old_shrine: 'campaignChapterOldShrine',
  },
  optionKey: {
    'dnd2024.combat.flanking.mode': 'campaignOptionKeyFlankingMode',
    'dnd2024.combat.flanking.payoff': 'campaignOptionKeyFlankingPayoff',
    'dnd2024.combat.flanking.die': 'campaignOptionKeyFlankingDie',
    'dnd2024.combat.movement.diagonal': 'campaignOptionKeyDiagonal',
  },
  optionValue: {
    off: 'campaignOptionValueOff',
    adjacent_ally: 'campaignOptionValueAdjacentAlly',
    opposite_sides: 'campaignOptionValueOppositeSides',
    advantage: 'campaignOptionValueAdvantage',
    bonus_die: 'campaignOptionValueBonusDie',
    flat: 'campaignOptionValueFlat',
    alternating: 'campaignOptionValueAlternating',
    steep: 'campaignOptionValueSteep',
  },
}

export function campaignEnumLabel(group: CampaignLabelGroup, value: unknown, t: Translate): string {
  const raw = String(value ?? '')
  const key = LABEL_KEYS[group][raw]
  return key ? t(key) : raw.replaceAll('_', ' ')
}

export const CAMPAIGN_TONE_PRESETS = [
  'Heroic adventure with room for humor',
  'Hopeful mystery',
  'Dark fantasy with hard choices',
  'Lighthearted exploration',
]

export function campaignToneOptions(current: string): string[] {
  return Array.from(new Set([...CAMPAIGN_TONE_PRESETS, current])).filter(Boolean)
}

/** Default table rules travel as canonical English strings; the form shows copy. */
const DEFAULT_TABLE_RULE_KEYS = [
  { canonical: 'Share spotlight', key: 'campaignDefaultRuleShareSpotlight', legacy: '让每位玩家都有表现机会' },
  { canonical: 'Pause when anyone asks', key: 'campaignDefaultRulePauseWhenAsked', legacy: '任何人提出暂停时立即停下确认' },
]

export function localizeTableRule(value: string, t: Translate): string {
  const hit = DEFAULT_TABLE_RULE_KEYS.find(rule => (
    rule.canonical === value || rule.legacy === value || t(rule.key) === value
  ))
  return hit ? t(hit.key) : value
}

export function canonicalTableRule(value: string, t: Translate): string {
  const hit = DEFAULT_TABLE_RULE_KEYS.find(rule => (
    rule.canonical === value || rule.legacy === value || t(rule.key) === value
  ))
  return hit ? hit.canonical : value
}

export function campaignSplitLines(text: string): string[] {
  return text.split(/\r?\n/).map(item => item.trim()).filter(Boolean)
}

export function campaignOptionKeyLabel(key: unknown, t: Translate): string {
  return campaignEnumLabel('optionKey', key, t)
}

export function campaignOptionValueLabel(value: unknown, t: Translate): string {
  if (typeof value === 'number') return `d${value}`
  return campaignEnumLabel('optionValue', value, t)
}

export function campaignRulesSummary(options: JsonRecord[], t: Translate): string {
  return options
    .filter(row => row.value !== row.default)
    .map(row => (
      `${campaignOptionKeyLabel(row.key, t)}${t('campaignOptionSeparator')}${campaignOptionValueLabel(row.value, t)}`
    ))
    .join(' · ')
}

/**
 * Flanking payoff and die do nothing while flanking itself is off: leaving
 * them editable would claim a change that never reaches resolution.
 */
export function campaignRulesRowDisabled(
  row: JsonRecord,
  state: { busy: boolean; isGm: boolean; hasAction: boolean; locked: boolean; flankingMode: string },
): boolean {
  if (state.busy || !state.isGm || !state.hasAction || state.locked) return true
  const supported = Array.isArray(row.supported) ? row.supported : []
  if (supported.length <= 1) return true
  const key = String(row.key || '')
  if (key.startsWith('dnd2024.combat.flanking.') && key !== 'dnd2024.combat.flanking.mode') {
    return state.flankingMode === 'off'
  }
  return false
}

/**
 * A tutorial or party branch that lands on an encounter only moves the player
 * into the authoritative combat tools once the server confirms requirements
 * are still unmet; the card itself never invents combat state.
 */
export function campaignShouldOpenCombat(campaign: unknown): boolean {
  if (!campaign || typeof campaign !== 'object') return false
  const tutorial = (campaign as JsonRecord).tutorial
  if (!tutorial || typeof tutorial !== 'object') return false
  const rec = tutorial as JsonRecord
  const step = rec.current_step
  if (!step || typeof step !== 'object') return false
  return rec.requirement_met === false && (step as JsonRecord).requires === 'combat_ended'
}
