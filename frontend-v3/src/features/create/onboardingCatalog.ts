import type { RuleSummary, WorldSummary } from '@/api/types'

export type RuleTier = 'story' | 'classic' | 'tactical'
export type RulePlaystyle = 'story' | 'combat' | 'investigation'

export interface RuleExperienceMeta {
  tier: RuleTier
  tierLabelKey: string
  playstyle: RulePlaystyle
  playstyleLabelKey: string
  diceHintKey: string
  cautionKey?: string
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
}

const INVESTIGATION_RE = /(coc|cthulhu|investigat|horror|mystery|sanity|occult|克苏鲁|调查|悬疑|恐怖)/i
const COMBAT_RE = /(dnd|d20|combat|tactical|dungeon|wuxia|battle|战斗|战棋|武侠|冒险)/i

/**
 * Derive beginner-friendly tier, playstyle, and dice explanation purely from server-declared
 * rule metadata (`dice_system`, `ruleset_runtime.capabilities`, `tags`, `description`).
 */
export function classifyRuleExperience(rule: RuleSummary): RuleExperienceMeta {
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

  const tier: RuleTier = hasTacticalEngine
    ? 'tactical'
    : (!dice || dice === 'none')
      ? 'story'
      : 'classic'

  let playstyle: RulePlaystyle = 'story'
  if (dice === 'd100' || INVESTIGATION_RE.test(hay)) {
    playstyle = 'investigation'
  } else if (hasTacticalEngine || dice === 'd20' || COMBAT_RE.test(hay)) {
    playstyle = 'combat'
  }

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

  const diceHintKey = dice === 'd100'
    ? 'ruleDiceHintD100'
    : dice === 'd20' || hasTacticalEngine
      ? 'ruleDiceHintD20'
      : (!dice || dice === 'none')
        ? 'ruleDiceHintNone'
        : 'ruleDiceHintGeneric'

  const cautionKey = playstyle === 'investigation' ? 'ruleCautionInvestigation' : undefined

  return {
    tier,
    tierLabelKey,
    playstyle,
    playstyleLabelKey,
    diceHintKey,
    cautionKey,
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
    })
  }
  return resolved
}
