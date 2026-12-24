import { watch } from 'vue'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { applyGameDefaultsConfig, restoreCreateWizardDraftToRefs } from '@/features/create/useCreatePersistence'
import type { CreateDraftData } from '@/features/create/createDraftStorage'
import { useCreateWizardDraftGuard } from './useCreateWizardGuard'
import type { CreateWizardState } from './useCreateWizardState'

export function buildCreateWizardSnapshot(state: CreateWizardState): string {
  return JSON.stringify([
    state.step.value,
    state.launchMode.value,
    state.selectedWorldId.value,
    state.adventureWorldId.value,
    state.templateWorldName.value,
    state.templateWorldDesc.value,
    state.customWorldName.value,
    state.customWorldDesc.value,
    state.generatedWorldId.value,
    state.adventureSelectedKey.value,
    state.adventureWorldName.value,
    state.adventureWorldDesc.value,
    state.selectedRuleId.value,
    state.lorebookPolicy.value,
    state.selectedLorebookIds.value,
    state.excludedDefaultLorebookIds.value,
    state.gameLanguage.value,
    state.difficulty.value,
    state.narrativePerspective.value,
    state.storyMode.value,
    state.gmStyleFollowWorld.value,
    state.gmTone.value,
    state.gmVerbosity.value,
    state.gmPace.value,
    state.gmCustomInstructions.value,
    state.advancementMode.value,
    state.advancementAuthority.value,
    state.soloMode.value,
    state.openRoom.value,
    state.roomPassword.value,
    state.mapBackgroundChoice.value,
    state.mapBackgroundFileName.value,
    state.coverFileName.value,
    state.importEmbeddedLore.value,
    state.party.value,
    state.aiSeed.value,
    state.seedCode.value,
    state.bindQqGroup.value,
  ])
}

export interface CreateWizardDraftHooks {
  syncPartyControls: () => void
  scheduleDraftSave: (draft: CreateDraftData, delayMs?: number) => void
}

export function useCreateWizardDraft(state: CreateWizardState, hooks: CreateWizardDraftHooks) {
  const settingsStore = useSettingsStore()
  const wizardDraftGuard = useCreateWizardDraftGuard(() => buildCreateWizardSnapshot(state), state.catalogueSettled)

  function applyGameDefaultsFromSettings() {
    applyGameDefaultsConfig(settingsStore.config.game_defaults as Record<string, unknown> | undefined, {
      narrativePerspective: state.narrativePerspective,
      storyMode: state.storyMode,
      gmStyleFollowWorld: state.gmStyleFollowWorld,
      gmTone: state.gmTone,
      gmVerbosity: state.gmVerbosity,
      gmPace: state.gmPace,
      gmCustomInstructions: state.gmCustomInstructions,
      advancementMode: state.advancementMode,
      advancementAuthority: state.advancementAuthority,
    })
  }

  function restoreDraft() {
    state.hasSavedDraft.value = restoreCreateWizardDraftToRefs({
      launchMode: state.launchMode,
      selectedWorldId: state.selectedWorldId,
      adventureWorldId: state.adventureWorldId,
      templateWorldName: state.templateWorldName,
      templateWorldDesc: state.templateWorldDesc,
      customWorldName: state.customWorldName,
      customWorldDesc: state.customWorldDesc,
      generatedWorldId: state.generatedWorldId,
      adventureWorldName: state.adventureWorldName,
      adventureWorldDesc: state.adventureWorldDesc,
      selectedRuleId: state.selectedRuleId,
      lorebookPolicy: state.lorebookPolicy,
      selectedLorebookIds: state.selectedLorebookIds,
      gameLanguage: state.gameLanguage,
      difficulty: state.difficulty,
      narrativePerspective: state.narrativePerspective,
      storyMode: state.storyMode,
      gmStyleFollowWorld: state.gmStyleFollowWorld,
      gmTone: state.gmTone,
      gmVerbosity: state.gmVerbosity,
      gmPace: state.gmPace,
      gmCustomInstructions: state.gmCustomInstructions,
      soloMode: state.soloMode,
      openRoom: state.openRoom,
      mapBackgroundChoice: state.mapBackgroundChoice,
      party: state.party,
      advancementMode: state.advancementMode,
      advancementAuthority: state.advancementAuthority,
      restoreAdventureKey: key => state.adventureSelection.restoreSelection(key),
      syncPartyControls: hooks.syncPartyControls,
    })
  }

  watch(
    [
      state.step,
      state.launchMode,
      state.selectedWorldId,
      state.adventureWorldId,
      state.templateWorldName,
      state.templateWorldDesc,
      state.customWorldName,
      state.customWorldDesc,
      state.generatedWorldId,
      state.adventureSelectedKey,
      state.adventureWorldName,
      state.adventureWorldDesc,
      state.selectedRuleId,
      state.lorebookPolicy,
      state.selectedLorebookIds,
      state.gameLanguage,
      state.difficulty,
      state.narrativePerspective,
      state.storyMode,
      state.gmStyleFollowWorld,
      state.gmTone,
      state.gmVerbosity,
      state.gmPace,
      state.gmCustomInstructions,
      state.soloMode,
      state.openRoom,
      state.mapBackgroundChoice,
      state.party,
    ],
    () => hooks.scheduleDraftSave({
      step: state.step.value,
      launchMode: state.launchMode.value,
      selectedWorldId: state.selectedWorldId.value,
      adventureWorldId: state.adventureWorldId.value,
      templateWorldName: state.templateWorldName.value,
      templateWorldDesc: state.templateWorldDesc.value,
      customWorldName: state.customWorldName.value,
      customWorldDesc: state.customWorldDesc.value,
      generatedWorldId: state.generatedWorldId.value,
      adventureSelectedKey: state.adventureSelectedKey.value,
      adventureWorldName: state.adventureWorldName.value,
      adventureWorldDesc: state.adventureWorldDesc.value,
      selectedRuleId: state.selectedRuleId.value,
      lorebookPolicy: state.lorebookPolicy.value,
      selectedLorebookIds: state.selectedLorebookIds.value,
      gameLanguage: state.gameLanguage.value,
      difficulty: state.difficulty.value,
      narrativePerspective: state.narrativePerspective.value,
      storyMode: state.storyMode.value,
      gmStyleFollowWorld: state.gmStyleFollowWorld.value,
      gmTone: state.gmTone.value,
      gmVerbosity: state.gmVerbosity.value,
      gmPace: state.gmPace.value,
      gmCustomInstructions: state.gmCustomInstructions.value,
      soloMode: state.soloMode.value,
      openRoom: state.openRoom.value,
      mapBackgroundChoice: state.mapBackgroundChoice.value,
      party: state.party.value,
    }),
    // flush: 'post' keeps the draft snapshot after the rule-linkage watcher in
    // useCreateCatalog (pre-flush) has applied its derived fields (e.g. soloMode).
    { deep: true, flush: 'post' },
  )

  return {
    wizardDraftGuard,
    applyGameDefaultsFromSettings,
    restoreDraft,
  }
}
