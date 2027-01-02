import { computed, watch } from 'vue'
import type { GameplayResponse, JsonRecord } from '@/api/modules/rulesetGameplay'
import { buildBattleTokens, type BattleToken } from './battleView'
import { localizeCombatTerm } from './combatSupport'
import { combatEventsFromResult } from './feedback'
import type { RulesetCombatActor } from '@/features/rulesets/contracts/playContract'
import { useCombatFx } from './useCombatFx'
import { useCombatPortraits } from './useCombatPortraits'
import { useFeedback } from './useFeedback'

export interface CombatHudOptions {
  gameKey: () => string
  actors: () => RulesetCombatActor[]
  currentActorId: () => string
  ownActorId: string
  gameplayRes: () => GameplayResponse | null
  t: (key: string, params?: Record<string, unknown>) => string
}

/**
 * Presentation glue for the combat stage: roster portraits (display only) and
 * floating result feedback driven by the resolved events of the latest submit
 * or decision response. Keeps the stage component within its line budget.
 */
export function useCombatHud(options: CombatHudOptions) {
  const { portraitForActor, loadCombatPortraits, reset: resetCombatPortraits } = useCombatPortraits(options.gameKey)
  const tokens = computed<BattleToken[]>(() => buildBattleTokens(
    options.actors(),
    options.currentActorId(),
    options.ownActorId,
    portraitForActor,
  ))
  const { floaters, play, clear } = useFeedback(() => ({
    miss: options.t('combatFeedbackMiss'),
    hit: options.t('combatFeedbackHit'),
    saveOk: options.t('combatFeedbackSaveOk'),
    saveFail: options.t('combatFeedbackSaveFail'),
    blocked: options.t('combatFeedbackBlocked'),
    condition: key => localizeCombatTerm(key, options.t),
  }))

  const { fxItems, play: playFx, clear: clearFx } = useCombatFx()

  watch(() => options.gameKey(), (key) => {
    resetCombatPortraits()
    clear()
    clearFx()
    if (key) void loadCombatPortraits()
  }, { immediate: true })

  watch(() => options.gameplayRes()?.result, (result) => {
    if (!result) return
    const events = combatEventsFromResult(result) as JsonRecord[]
    if (events.length) {
      play(events)
      playFx(events, options.currentActorId())
    }
  })

  return { tokens, floaters, fxItems, portraitForActor, loadCombatPortraits }
}
