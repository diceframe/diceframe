import { townSound } from '../sound'
import type { PlayerOrigin, TownPlayerProfile } from '../types'
import { randomSeedCode } from '../worldSeed'
import { hd2dTopologies, origins, ruleSystems, scenarioKinds } from './wizardConstants'
import type { WizardState } from './useWizardState'

export function useWizardDraft(
  state: WizardState,
  deps: {
    applyThemeDefaults: (nextThemeId: string) => void
    selectOrigin: (nextOrigin: PlayerOrigin) => void
    onCreated: (townId: string) => void
  },
) {
  const {
    store,
    themeId,
    townName,
    atmosphereId,
    artStylePreset,
    artStyleCustomPrompt,
    doomTicks,
    useTokenMode,
    castList,
    scenarioSource,
    scenarioPrompt,
    customScenarioTitle,
    customScenarioHook,
    customScenarioPhases,
    selectedAdventureId,
    customLoreEntries,
    selectedLorebooks,
    playerName,
    origin,
    avatarStats,
    selectedSkinUrl,
    playerAvatarUrl,
    seed,
    ruleSystem,
    storyteller,
    scenarioKind,
    hd2dTopology,
    selectedMapTemplateId,
    submitting,
    activeAtmosphere,
  } = state
  const { applyThemeDefaults, selectOrigin, onCreated } = deps

  async function submitCreate() {
    if (submitting.value) return
    submitting.value = true
    try {
      const resolvedHeroSheet = useTokenMode.value && playerAvatarUrl.value
        ? `token:${playerAvatarUrl.value}`
        : selectedSkinUrl.value
      if (resolvedHeroSheet) {
        store.avatarSpriteUrl = resolvedHeroSheet
      }
      const profile: TownPlayerProfile = {
        name: playerName.value.trim() || store.copy.wizardPlayerNameDefault,
        hairColor: '#4a3525',
        outfitColor: '#2a7f62',
        skinColor: '#fce0c8',
        accentColor: '#f4a261',
        origin: origin.value,
        avatarUrl: playerAvatarUrl.value,
        spriteSheetUrl: resolvedHeroSheet,
      }
      const styleObj = store.copy.v4.wizardArtStyles.find((s) => s.id === artStylePreset.value)
      const customScenario =
        scenarioSource.value === 'custom' && customScenarioTitle.value.trim()
          ? {
              title: customScenarioTitle.value.trim(),
              hook: customScenarioHook.value.trim() || scenarioPrompt.value.trim(),
              phases: customScenarioPhases.value,
              source: 'custom',
            }
          : undefined

      const created = await store.createTown(
        townName.value,
        seed.value,
        'valley',
        themeId.value,
        selectedLorebooks.value,
        {
          playerProfile: profile,
          playStyle: 'cozy',
          playMode: doomTicks.value === 0 ? 'aquarium' : 'trpg',
          ruleSystem: ruleSystem.value,
          doomTicks: doomTicks.value,
          avatarStats: { ...avatarStats.value },
          artStyle: {
            preset: artStylePreset.value,
            prompt: artStyleCustomPrompt.value.trim() || styleObj?.prompt || '',
          },
          customScenario,
          adventureId: scenarioSource.value === 'df_adventure' ? selectedAdventureId.value : '',
          customLoreEntries: customLoreEntries.value,
          initialNpcs: castList.value,
          startWeather: activeAtmosphere.value.weather,
          startMinutes: activeAtmosphere.value.minutes,
          mapMode: 'preset',
          storyteller: storyteller.value,
          scenarioKind: scenarioKind.value,
          hd2dTopology: hd2dTopology.value,
          mapTemplateId: selectedMapTemplateId.value || undefined,
        },
      )
      onCreated(created.id)
    } finally {
      submitting.value = false
    }
  }

  function randomizeSpark() {
    townSound.click()
    if (store.themes.length > 0) {
      const picked = store.themes[Math.floor(Math.random() * store.themes.length)]
      applyThemeDefaults(picked.id)
    }
    seed.value = randomSeedCode()
    const styles = store.copy.v4.wizardArtStyles
    artStylePreset.value = styles[Math.floor(Math.random() * styles.length)].id
    const atmos = store.copy.v4.openingAtmospheres
    atmosphereId.value = atmos[Math.floor(Math.random() * atmos.length)].id
    hd2dTopology.value = hd2dTopologies[Math.floor(Math.random() * hd2dTopologies.length)]
    scenarioKind.value = scenarioKinds[Math.floor(Math.random() * scenarioKinds.length)]
    doomTicks.value = [8, 12, 18, 0][Math.floor(Math.random() * 4)]
    ruleSystem.value = ruleSystems[Math.floor(Math.random() * ruleSystems.length)]
    selectOrigin(origins[Math.floor(Math.random() * origins.length)])
  }

  return {
    submitCreate,
    randomizeSpark,
  }
}
