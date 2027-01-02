import { defineAsyncComponent } from 'vue'
import { registerRulesetUi } from '@/features/rulesets/uiRegistry'
import { defaultBattlemapForRule } from './combat/battlemapAssets'

/**
 * Rule ids and runtime id served by the dnd2024 ruleset module. The runtime id
 * comes from `/api/rules` (`ruleset_runtime.id`) and gameplay responses, so
 * custom rules bound to the same runtime resolve the same UI.
 */
export const DND2024_UI_RULESET_IDS = ['dnd2024_srd', 'core:dnd2024'] as const

export function registerDnd2024Ui(): void {
  registerRulesetUi({
    ids: DND2024_UI_RULESET_IDS,
    // Async components keep the heavy combat bundle out of the app entry chunk.
    combatStage: defineAsyncComponent(() => import('./combat/Dnd2024CombatStage.vue')),
    decisionBanner: defineAsyncComponent(() => import('./combat/CombatDecisionBanner.vue')),
    encounterPrep: defineAsyncComponent(() => import('./combat/EncounterPrepPanel.vue')),
    fieldPanel: defineAsyncComponent(() => import('./field/Dnd2024FieldPanel.vue')),
    authoritativeBuilder: defineAsyncComponent(() => import('./builder/AuthoritativeCharacterBuilder.vue')),
    actorDossierPanel: defineAsyncComponent(() => import('./ActorDossierMechanicsCard.vue')),
    defaultBattlemap: defaultBattlemapForRule,
  })
}

registerDnd2024Ui()
