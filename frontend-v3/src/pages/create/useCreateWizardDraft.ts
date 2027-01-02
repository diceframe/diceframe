import { watch } from 'vue'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { applyGameDefaultsConfig, restoreCreateWizardDraftToRefs } from '@/features/create/useCreatePersistence'
import type { CreateDraftData } from '@/features/create/createDraftStorage'
import { useCreateWizardDraftGuard } from './useCreateWizardGuard'
import type { CreateWizardState } from './useCreateWizardState'

export interface CreateWizardDraftField {
  read: () => unknown
  write: (value: unknown) => void
}

function refField<T>(ref: { value: T }): CreateWizardDraftField {
  return {
    read: () => ref.value,
    write: (value: unknown) => { ref.value = value as T },
  }
}

export function createWizardFields(state: CreateWizardState): CreateWizardDraftField[] {
  return [
    refField(state.step),
    refField(state.launchMode),
    refField(state.selectedWorldId),
    refField(state.adventureWorldId),
    refField(state.templateWorldName),
    refField(state.templateWorldDesc),
    refField(state.customWorldName),
    refField(state.customWorldDesc),
    refField(state.generatedWorldId),
    refField(state.adventureSelectedKey),
    refField(state.adventureWorldName),
    refField(state.adventureWorldDesc),
    refField(state.selectedRuleId),
    refField(state.lorebookPolicy),
    refField(state.selectedLorebookIds),
    refField(state.excludedDefaultLorebookIds),
    refField(state.gameLanguage),
    refField(state.difficulty),
    refField(state.narrativePerspective),
    refField(state.storyMode),
    refField(state.gmStyleFollowWorld),
    refField(state.gmTone),
    refField(state.gmVerbosity),
    refField(state.gmPace),
    refField(state.gmCustomInstructions),
    refField(state.advancementMode),
    refField(state.advancementAuthority),
    refField(state.soloMode),
    refField(state.playerRollMode),
    refField(state.openRoom),
    refField(state.roomPassword),
    refField(state.mapBackgroundChoice),
    refField(state.mapBackgroundFileName),
    refField(state.coverFileName),
    refField(state.importEmbeddedLore),
    refField(state.party),
    refField(state.initialCast),
    refField(state.aiSeed),
    refField(state.seedCode),
    refField(state.bindQqGroup),
  ]
}

export function buildCreateWizardSnapshot(state: CreateWizardState): string {
  return JSON.stringify(createWizardFields(state).map(field => field.read()))
}

export interface CreateWizardDraftHooks {
  syncPartyControls: () => void
  scheduleDraftSave: (draft: CreateDraftData, delayMs?: number) => void
}

export function useCreateWizardDraft(state: CreateWizardState, hooks: CreateWizardDraftHooks) {
  const settingsStore = useSettingsStore()
  const wizardDraftGuard = useCreateWizardDraftGuard(
    () => buildCreateWizardSnapshot(state),
    state.catalogueSettled,
    createWizardFields(state),
  )

  function applyGameDefaultsFromSettings() {
    wizardDraftGuard.autoFill(() => {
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
      playerRollMode: state.playerRollMode,
      openRoom: state.openRoom,
      mapBackgroundChoice: state.mapBackgroundChoice,
      party: state.party,
      initialCast: state.initialCast,
      advancementMode: state.advancementMode,
      advancementAuthority: state.advancementAuthority,
      restoreAdventureKey: key => state.adventureSelection.restoreSelection(key),
      syncPartyControls: hooks.syncPartyControls,
    })
    wizardDraftGuard.captureBaseline()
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
      state.playerRollMode,
      state.openRoom,
      state.mapBackgroundChoice,
      state.party,
      state.initialCast,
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
      playerRollMode: String(state.playerRollMode.value || 'self'),
      openRoom: state.openRoom.value,
      mapBackgroundChoice: state.mapBackgroundChoice.value,
      party: state.party.value,
      initialCast: state.initialCast.value,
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
