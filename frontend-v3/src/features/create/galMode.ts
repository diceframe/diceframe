/**
 * GAL gameplay mode creation contract (mirrors src/gameplays/gal & frontend-v2/src/features/create/galMode.ts).
 *
 * Backend requires: play_mode === 'gal' && rule_id === 'gal_narrative' && solo === true.
 */

export const GAL_RULE_ID = 'gal_narrative'

export type CreatePlayMode = 'free' | 'adventure' | 'gal'

export interface GalRuleState {
  playMode: CreatePlayMode
  solo: boolean
}

export function galLinkageForRule(
  previousRule: string,
  nextRule: string,
  state: GalRuleState,
): GalRuleState | null {
  if (nextRule === GAL_RULE_ID) {
    if (state.playMode === 'gal' && state.solo) return null
    return { playMode: 'gal', solo: true }
  }
  if (previousRule === GAL_RULE_ID && state.playMode === 'gal') {
    return { playMode: 'free', solo: state.solo }
  }
  return null
}

export function galLinkageForActiveRule(
  activeRule: string,
  state: GalRuleState,
): GalRuleState | null {
  if (activeRule === GAL_RULE_ID) {
    if (state.playMode === 'gal' && state.solo) return null
    return { playMode: 'gal', solo: true }
  }
  if (state.playMode === 'gal') {
    return { playMode: 'free', solo: state.solo }
  }
  return null
}

export function nonGalFallbackRule(candidates: Array<string | undefined | null>): string {
  const hit = candidates
    .map(value => String(value || '').trim())
    .find(id => id && id !== GAL_RULE_ID)
  return hit || 'freeform'
}

export function galCreateIsConsistent(ruleId: string, playMode: string, solo: boolean): boolean {
  if (ruleId === GAL_RULE_ID) return playMode === 'gal' && solo
  return playMode !== 'gal'
}
