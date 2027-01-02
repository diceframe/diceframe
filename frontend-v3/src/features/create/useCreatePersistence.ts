import { onBeforeUnmount, type Ref } from 'vue'
import { lorebookApi } from '@/api/endpoints'
import type { LorebookCard } from '@/api/types'
import type { LorebookPolicy } from '@/pages/create/CreateCatalogPickers.vue'
import type { PartyDraft } from '@/pages/create/CreatePartyStep.vue'
import type { LaunchMode } from '@/pages/create/CreateStep1World.vue'
import { loadCreateWizardDraft, saveCreateWizardDraft, type CreateDraftData } from './createDraftStorage'
import type { InitialCastDraft } from '@/features/gal/initialCast'
import { discoverRuleBuilder, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'

export interface CreateDraftTargets {
  launchMode: Ref<LaunchMode>
  selectedWorldId: Ref<string>
  adventureWorldId: Ref<string>
  templateWorldName: Ref<string>
  templateWorldDesc: Ref<string>
  customWorldName: Ref<string>
  customWorldDesc: Ref<string>
  generatedWorldId: Ref<string>
  adventureWorldName: Ref<string>
  adventureWorldDesc: Ref<string>
  selectedRuleId: Ref<string>
  lorebookPolicy: Ref<LorebookPolicy>
  selectedLorebookIds: Ref<string[]>
  gameLanguage: Ref<string>
  difficulty: Ref<'easy' | 'standard' | 'hard'>
  narrativePerspective: Ref<'auto' | 'immersive' | 'third_person'>
  storyMode: Ref<'prose' | 'dialogue'>
  gmStyleFollowWorld: Ref<boolean>
  gmTone: Ref<string>
  gmVerbosity: Ref<string>
  gmPace: Ref<string>
  gmCustomInstructions: Ref<string>
  soloMode: Ref<boolean>
  playerRollMode: Ref<string | number>
  openRoom: Ref<boolean>
  mapBackgroundChoice: Ref<string>
  party: Ref<PartyDraft[]>
  initialCast?: Ref<InitialCastDraft[]>
  advancementMode: Ref<'milestone' | 'xp'>
  advancementAuthority: Ref<'ai_gm' | 'gm'>
  restoreAdventureKey: (key: string) => void
  syncPartyControls: () => void
}

export function applyGameDefaultsConfig(
  defaults: Record<string, unknown> | undefined | null,
  targets: Pick<
    CreateDraftTargets,
    'narrativePerspective' | 'storyMode' | 'gmStyleFollowWorld' | 'gmTone' | 'gmVerbosity' | 'gmPace' | 'gmCustomInstructions' | 'advancementMode' | 'advancementAuthority'
  >,
) {
  if (!defaults || typeof defaults !== 'object') return
  if (defaults.narrative_perspective === 'auto' || defaults.narrative_perspective === 'immersive' || defaults.narrative_perspective === 'third_person') {
    targets.narrativePerspective.value = defaults.narrative_perspective
  }
  if (defaults.story_mode === 'prose' || defaults.story_mode === 'dialogue') {
    targets.storyMode.value = defaults.story_mode
  }
  if (defaults.gm_style_override && typeof defaults.gm_style_override === 'object') {
    const ov = defaults.gm_style_override as Record<string, unknown>
    targets.gmStyleFollowWorld.value = false
    if (typeof ov.tone === 'string') targets.gmTone.value = ov.tone
    if (typeof ov.verbosity === 'string' && ov.verbosity) targets.gmVerbosity.value = ov.verbosity
    if (typeof ov.pace === 'string' && ov.pace) targets.gmPace.value = ov.pace
    if (typeof ov.custom_instructions === 'string') targets.gmCustomInstructions.value = ov.custom_instructions
  } else if (defaults.gm_style_override === null) {
    targets.gmStyleFollowWorld.value = true
  }
  if (defaults.advancement_mode === 'milestone' || defaults.advancement_mode === 'xp') {
    targets.advancementMode.value = defaults.advancement_mode
  }
  if (defaults.advancement_authority === 'ai_gm' || defaults.advancement_authority === 'gm') {
    targets.advancementAuthority.value = defaults.advancement_authority
  }
}

export function restoreCreateWizardDraftToRefs(targets: CreateDraftTargets): boolean {
  const d = loadCreateWizardDraft()
  if (!d) return false
  if (d.launchMode) targets.launchMode.value = d.launchMode
  if (typeof d.selectedWorldId === 'string') targets.selectedWorldId.value = d.selectedWorldId
  if (typeof d.adventureWorldId === 'string') targets.adventureWorldId.value = d.adventureWorldId
  if (typeof d.templateWorldName === 'string') targets.templateWorldName.value = d.templateWorldName
  if (typeof d.templateWorldDesc === 'string') targets.templateWorldDesc.value = d.templateWorldDesc
  if (typeof d.customWorldName === 'string') targets.customWorldName.value = d.customWorldName
  if (typeof d.customWorldDesc === 'string') targets.customWorldDesc.value = d.customWorldDesc
  if (typeof d.generatedWorldId === 'string') targets.generatedWorldId.value = d.generatedWorldId
  if (typeof d.adventureSelectedKey === 'string' && d.adventureSelectedKey) targets.restoreAdventureKey(d.adventureSelectedKey)
  if (typeof d.adventureWorldName === 'string') targets.adventureWorldName.value = d.adventureWorldName
  if (typeof d.adventureWorldDesc === 'string') targets.adventureWorldDesc.value = d.adventureWorldDesc
  if (typeof d.selectedRuleId === 'string' && d.selectedRuleId) targets.selectedRuleId.value = d.selectedRuleId
  if (d.lorebookPolicy) targets.lorebookPolicy.value = d.lorebookPolicy
  if (Array.isArray(d.selectedLorebookIds)) targets.selectedLorebookIds.value = d.selectedLorebookIds.map(String)
  if (typeof d.gameLanguage === 'string' && d.gameLanguage) targets.gameLanguage.value = d.gameLanguage
  if (d.difficulty) targets.difficulty.value = d.difficulty
  if (d.narrativePerspective) targets.narrativePerspective.value = d.narrativePerspective
  if (d.storyMode) targets.storyMode.value = d.storyMode
  if (typeof d.gmStyleFollowWorld === 'boolean') targets.gmStyleFollowWorld.value = d.gmStyleFollowWorld
  if (typeof d.gmTone === 'string') targets.gmTone.value = d.gmTone
  if (typeof d.gmVerbosity === 'string' && d.gmVerbosity) targets.gmVerbosity.value = d.gmVerbosity
  if (typeof d.gmPace === 'string' && d.gmPace) targets.gmPace.value = d.gmPace
  if (typeof d.gmCustomInstructions === 'string') targets.gmCustomInstructions.value = d.gmCustomInstructions
  if (typeof d.soloMode === 'boolean') targets.soloMode.value = d.soloMode
  if (d.playerRollMode === 'off' || d.playerRollMode === 'self' || d.playerRollMode === 'party') {
    targets.playerRollMode.value = d.playerRollMode
  }
  if (typeof d.openRoom === 'boolean') targets.openRoom.value = d.openRoom
  if (typeof d.mapBackgroundChoice === 'string' && d.mapBackgroundChoice) targets.mapBackgroundChoice.value = d.mapBackgroundChoice
  if (Array.isArray(d.party) && d.party.length) {
    targets.party.value = d.party
    targets.syncPartyControls()
  }
  if (targets.initialCast && Array.isArray(d.initialCast)) {
    targets.initialCast.value = d.initialCast
  }
  return true
}

/**
 * Per-session cache for create-wizard catalog lookups and debounced draft persistence.
 * Ensures the debounce timer is always cleared on component unmount.
 */
export function useCreatePersistence() {
  const ruleBuilderCache = new Map<string, RuleBuilderDiscovery>()
  const worldLorebookCache = new Map<string, LorebookCard[]>()
  let draftSaveTimer: number | null = null

  async function discoverRuleBuilderCached(ruleId: string, language: string): Promise<RuleBuilderDiscovery> {
    const key = `${ruleId}:${language}`
    const cached = ruleBuilderCache.get(key)
    if (cached) return cached
    const fresh = await discoverRuleBuilder(ruleId, language)
    ruleBuilderCache.set(key, fresh)
    return fresh
  }

  async function loadWorldLorebooksCached(worldId: string): Promise<LorebookCard[]> {
    if (!worldId) return []
    const cached = worldLorebookCache.get(worldId)
    if (cached) return cached
    const res = await lorebookApi.books(worldId, false)
    const list = res.books || res.lorebooks || []
    worldLorebookCache.set(worldId, list)
    return list
  }

  function invalidateWorldLorebooks(worldId?: string) {
    if (worldId) worldLorebookCache.delete(worldId)
    else worldLorebookCache.clear()
  }

  function scheduleDraftSave(draft: CreateDraftData, delayMs = 250) {
    if (draftSaveTimer !== null) window.clearTimeout(draftSaveTimer)
    draftSaveTimer = window.setTimeout(() => {
      draftSaveTimer = null
      saveCreateWizardDraft(draft)
    }, delayMs)
  }

  onBeforeUnmount(() => {
    if (draftSaveTimer !== null) {
      window.clearTimeout(draftSaveTimer)
      draftSaveTimer = null
    }
  })

  return {
    discoverRuleBuilderCached,
    loadWorldLorebooksCached,
    invalidateWorldLorebooks,
    scheduleDraftSave,
  }
}
