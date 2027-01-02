import type { RuleSummary, WorldSummary } from '@/api/types'

export type RuleTier = 'story' | 'classic' | 'tactical'
export type RulePlaystyle = 'story' | 'combat' | 'investigation'

export interface RuleExperienceMeta {
  tier: RuleTier
  tierLabelKey: string
  playstyle: RulePlaystyle
  playstyleLabelKey: string
  diceHintKey: string
  diceHintText?: string
  cautionKey?: string
  cautionText?: string
}

function resolveDeclaredText(raw: string | Record<string, string> | undefined, locale = ''): string | undefined {
  if (!raw) return undefined
  if (typeof raw === 'string') return raw.trim() || undefined
  if (typeof raw === 'object') {
    const lc = locale.toLowerCase()
    const exact = raw[locale] || (lc.startsWith('zh') ? raw['zh-CN'] || raw.zh : undefined) || raw[lc.split('-')[0] || ''] || raw.en || Object.values(raw).find(Boolean)
    return typeof exact === 'string' && exact.trim() ? exact.trim() : undefined
  }
  return undefined
}

const VALID_TIERS = new Set<RuleTier>(['story', 'classic', 'tactical'])
const VALID_STYLES = new Set<RulePlaystyle>(['story', 'combat', 'investigation'])
const DICE_HINT_MAP: Record<string, string> = {
  none: 'ruleDiceHintNone',
  d20: 'ruleDiceHintD20',
  d100: 'ruleDiceHintD100',
  generic: 'ruleDiceHintGeneric',
}
const CAUTION_KEY_MAP: Record<string, string> = {
  investigation: 'ruleCautionInvestigation',
}

export interface QuickStarterBlueprint {
  id: string
  titleKey: string
  taglineKey: string
  badgeKey: string
  defaultHeroKey: string
  worldCandidates: string[]
  ruleCandidates: string[]
  playstyle: RulePlaystyle
  adventureId?: string
  playMode?: 'free' | 'adventure' | 'gal'
  solo?: boolean
}

export interface ResolvedQuickStarter {
  id: string
  titleKey: string
  taglineKey: string
  badgeKey: string
  defaultHeroKey: string
  worldId: string
  worldName: string
  ruleId: string
  playstyle: RulePlaystyle
  adventureId?: string
  playMode?: 'free' | 'adventure' | 'gal'
  solo?: boolean
}

const INVESTIGATION_RE = /(coc|cthulhu|investigat|horror|mystery|sanity|occult|克苏鲁|调查|悬疑|恐怖)/i
const COMBAT_RE = /(dnd|d20|combat|tactical|dungeon|wuxia|battle|战斗|战棋|武侠|冒险)/i

/**
 * Derive beginner-friendly tier, playstyle, and dice explanation from server-declared
 * `rule.experience` first, falling back gracefully to `dice_system`, `ruleset_runtime.capabilities`,
 * and rule metadata for legacy or user-authored rules without an explicit declaration.
 */
export function classifyRuleExperience(rule: RuleSummary, locale = ''): RuleExperienceMeta {
  const declared = rule.experience && typeof rule.experience === 'object' ? rule.experience : null
  const dice = String(rule.dice_system || '').toLowerCase().trim()
  const caps = (rule.ruleset_runtime?.capabilities || {}) as Record<string, unknown>
  const hasTacticalEngine = Boolean(
    caps.deterministic_combat
    || caps.authoritative_combat
    || caps.authoritative_intents
    || caps.character_workbench
    || caps.character_builder === 'professional'
    || caps.character_builder === true,
  )
  const hay = [
    rule.rule_id,
    rule.name,
    rule.description,
    ...(Array.isArray(rule.tags) ? rule.tags : []),
  ].filter(Boolean).join(' ')

  const inferredTier: RuleTier = hasTacticalEngine
    ? 'tactical'
    : (!dice || dice === 'none')
      ? 'story'
      : 'classic'
  const tier: RuleTier = declared?.tier && VALID_TIERS.has(declared.tier) ? declared.tier : inferredTier

  let inferredStyle: RulePlaystyle = 'story'
  if (dice === 'd100' || INVESTIGATION_RE.test(hay)) {
    inferredStyle = 'investigation'
  } else if (hasTacticalEngine || dice === 'd20' || COMBAT_RE.test(hay)) {
    inferredStyle = 'combat'
  }
  const playstyle: RulePlaystyle = declared?.playstyle && VALID_STYLES.has(declared.playstyle)
    ? declared.playstyle
    : inferredStyle

  const tierLabelKey = tier === 'tactical'
    ? 'ruleTierTactical'
    : tier === 'classic'
      ? 'ruleTierClassic'
      : 'ruleTierStory'

  const playstyleLabelKey = playstyle === 'combat'
    ? 'ruleStyleCombat'
    : playstyle === 'investigation'
      ? 'ruleStyleInvestigation'
      : 'ruleStyleStory'

  const inferredDiceHintKey = dice === 'd100'
    ? 'ruleDiceHintD100'
    : dice === 'd20' || hasTacticalEngine
      ? 'ruleDiceHintD20'
      : (!dice || dice === 'none')
        ? 'ruleDiceHintNone'
        : 'ruleDiceHintGeneric'
  const diceHintKey = (declared?.dice_hint_key && DICE_HINT_MAP[declared.dice_hint_key]) || inferredDiceHintKey
  const diceHintText = resolveDeclaredText(declared?.dice_hint, locale)

  const cautionKey = declared
    ? (declared.caution_key ? CAUTION_KEY_MAP[declared.caution_key] : undefined)
    : (playstyle === 'investigation' ? 'ruleCautionInvestigation' : undefined)
  const cautionText = resolveDeclaredText(declared?.caution, locale)

  return {
    tier,
    tierLabelKey,
    playstyle,
    playstyleLabelKey,
    diceHintKey,
    ...(diceHintText ? { diceHintText } : {}),
    ...(cautionKey ? { cautionKey } : {}),
    ...(cautionText ? { cautionText } : {}),
  }
}

export const QUICK_STARTER_BLUEPRINTS: QuickStarterBlueprint[] = [
  {
    id: 'starter-fantasy',
    titleKey: 'starterFantasyTitle',
    taglineKey: 'starterFantasyTagline',
    badgeKey: 'ruleTierStory',
    defaultHeroKey: 'starterFantasyHero',
    worldCandidates: ['default_fantasy', 'default_fantasy_en', 'freeform_sandbox'],
    ruleCandidates: ['freeform_fantasy', 'tavern_free'],
    playstyle: 'story',
  },
  {
    id: 'starter-mystery',
    titleKey: 'starterMysteryTitle',
    taglineKey: 'starterMysteryTagline',
    badgeKey: 'ruleStyleInvestigation',
    defaultHeroKey: 'starterMysteryHero',
    worldCandidates: ['coc_horror', 'coc_horror_en', 'greymoor'],
    ruleCandidates: ['freeform_coc'],
    playstyle: 'investigation',
  },
  {
    id: 'starter-cyber',
    titleKey: 'starterCyberTitle',
    taglineKey: 'starterCyberTagline',
    badgeKey: 'ruleTierStory',
    defaultHeroKey: 'starterCyberHero',
    worldCandidates: ['scifi_cyberpunk', 'scifi_cyberpunk_en'],
    ruleCandidates: ['freeform_cyberpunk'],
    playstyle: 'story',
  },
  {
    id: 'starter-d20-combat',
    titleKey: 'starterCombatTitle',
    taglineKey: 'starterCombatTagline',
    badgeKey: 'ruleStyleCombat',
    defaultHeroKey: 'starterCombatHero',
    worldCandidates: ['default_fantasy', 'default_fantasy_en'],
    ruleCandidates: ['base_d20', 'base_d20_en', 'dnd5e'],
    playstyle: 'combat',
  },
  {
    id: 'starter-lighthouse-summer',
    titleKey: 'starterLighthouseTitle',
    taglineKey: 'starterLighthouseTagline',
    badgeKey: 'starterLighthouseBadge',
    defaultHeroKey: 'starterLighthouseHero',
    worldCandidates: ['horizon_strait', 'horizon_strait_en'],
    ruleCandidates: ['gal_narrative'],
    adventureId: 'core:lighthouse_summer',
    playMode: 'gal',
    solo: true,
    playstyle: 'story',
  },
]

function pickWorld(worlds: WorldSummary[], candidates: string[], preferEn: boolean): WorldSummary | undefined {
  const ordered = preferEn
    ? [...candidates.filter(c => c.endsWith('_en')), ...candidates.filter(c => !c.endsWith('_en'))]
    : candidates
  for (const id of ordered) {
    const match = worlds.find(w => String(w.world_id || w.id || '') === id)
    if (match) return match
  }
  return undefined
}

function pickRule(rules: RuleSummary[], candidates: string[], preferEn: boolean): RuleSummary | undefined {
  const ordered = preferEn
    ? [...candidates.filter(c => c.endsWith('_en')), ...candidates.filter(c => !c.endsWith('_en'))]
    : candidates
  for (const id of ordered) {
    const match = rules.find(r => r.rule_id === id)
    if (match) return match
  }
  return undefined
}

export function resolveQuickStarters(
  worlds: WorldSummary[],
  rules: RuleSummary[],
  locale: string,
): ResolvedQuickStarter[] {
  const preferEn = !String(locale || '').toLowerCase().startsWith('zh')
  const resolved: ResolvedQuickStarter[] = []
  for (const bp of QUICK_STARTER_BLUEPRINTS) {
    const world = pickWorld(worlds, bp.worldCandidates, preferEn)
    const rule = pickRule(rules, bp.ruleCandidates, preferEn)
    if (!world || !rule) continue
    const worldId = String(world.world_id || world.id || '')
    resolved.push({
      id: bp.id,
      titleKey: bp.titleKey,
      taglineKey: bp.taglineKey,
      badgeKey: bp.badgeKey,
      defaultHeroKey: bp.defaultHeroKey,
      worldId,
      worldName: String(world.name || world.world_name || worldId),
      ruleId: rule.rule_id,
      playstyle: bp.playstyle,
      ...(bp.adventureId ? { adventureId: bp.adventureId } : {}),
      ...(bp.playMode ? { playMode: bp.playMode } : {}),
      ...(bp.solo !== undefined ? { solo: bp.solo } : {}),
    })
  }
  return resolved
}
