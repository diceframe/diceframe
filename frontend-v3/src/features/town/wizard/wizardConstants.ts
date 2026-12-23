import type {
  PlayerOrigin,
  TownAvatarStats,
  TownRuleSystem,
  TownScenarioKind,
  TownSkillName,
  TownStoryteller,
} from '../types'

export type StudioTab = 'mode' | 'cast' | 'story' | 'rules'
export type LoreDrawerKind = 'none' | 'manual' | 'ai' | 'df'

export const origins: PlayerOrigin[] = ['farmer', 'merchant', 'miner']
export const ruleSystems: TownRuleSystem[] = ['d20', 'd100', 'narrative']
export const skillList: TownSkillName[] = ['perception', 'insight', 'persuasion', 'stealth']
export const storytellers: TownStoryteller[] = ['peaceful', 'dramatic', 'randy']
export const scenarioKinds: TownScenarioKind[] = [
  'mystery',
  'werewolf',
  'battle_royale',
  'council_vote',
  'relic_hunt',
  'slice_of_life',
]
export const hd2dTopologies = ['river_valley', 'snow_hollow', 'island_ring', 'peninsula', 'twin_rivers', 'ring_town'] as const

export const STYLE_SWATCHES: Record<string, [string, string, string]> = {
  watercolor_rpg: ['#d4a656', '#6da353', '#3b82a6'],
  ink_wuxia: ['#2d6a6e', '#d99b43', '#e8e0cc'],
  cozy_ghibli: ['#74b45e', '#f2c96b', '#6cb6d8'],
  steampunk_brass: ['#b68436', '#6d4c3d', '#3e4c5e'],
  dark_gothic: ['#334155', '#52796f', '#c99738'],
}

export function avatarStatsForOrigin(origin: PlayerOrigin): TownAvatarStats {
  if (origin === 'farmer') return { perception: 3, insight: 2, persuasion: 2, stealth: 2 }
  if (origin === 'merchant') return { perception: 2, insight: 3, persuasion: 4, stealth: 1 }
  return { perception: 4, insight: 2, persuasion: 1, stealth: 3 }
}
