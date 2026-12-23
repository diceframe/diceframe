import { computed } from 'vue'
import { townSound } from '../sound'
import { randomSeedCode } from '../worldSeed'
import type { WizardState } from './useWizardState'

export function useWizardTheme(
  state: WizardState,
  deps: {
    loadHeroSprite: (url: string, fallbackPortrait?: string) => void
    loadNpcSprite: (url?: string) => void
    loadDefaultCastForTheme: (tid: string) => void
  },
) {
  const {
    store,
    themeId,
    townName,
    seed,
    hd2dTopology,
    scenarioKind,
    useTokenMode,
    playerAvatarUrl,
    editingNpc,
    orderedWardrobe,
    skinGalleryOpen,
    skinGalleryTarget,
    skinGalleryWorld,
  } = state
  const { loadHeroSprite, loadNpcSprite, loadDefaultCastForTheme } = deps

  const skinGalleryThemes = computed(() =>
    store.themes.filter((th) => orderedWardrobe.value.some((w) => w.worldId === th.id)),
  )

  const filteredWardrobeSkins = computed(() => {
    const list = orderedWardrobe.value
    if (skinGalleryWorld.value === 'all') return list
    return list.filter((w) => w.worldId === skinGalleryWorld.value)
  })

  function openSkinGallery(target: 'hero' | 'npc') {
    townSound.click()
    skinGalleryTarget.value = target
    skinGalleryWorld.value = 'all'
    skinGalleryOpen.value = true
  }

  function selectWardrobeSkin(item: (typeof orderedWardrobe.value)[number]) {
    townSound.click()
    if (skinGalleryTarget.value === 'hero') {
      useTokenMode.value = false
      loadHeroSprite(item.spriteSheetUrl)
      if (!playerAvatarUrl.value.startsWith('/api/town/custom-portraits/')) {
        playerAvatarUrl.value = item.portraitUrl
      }
    } else if (editingNpc.value) {
      editingNpc.value.spriteSheetUrl = item.spriteSheetUrl
      if (!editingNpc.value.avatarUrl.startsWith('/api/town/custom-portraits/')) {
        editingNpc.value.avatarUrl = item.portraitUrl
      }
      loadNpcSprite(item.spriteSheetUrl)
    }
    skinGalleryOpen.value = false
  }

  function skinWorldDisplayName(worldId: string): string {
    if (worldId === 'universal') return store.copy.v4.wizardTemplateUniversalTab
    const th = store.themes.find((t) => t.id === worldId)
    if (!th) return worldId
    return store.locale === 'en' ? th.name_en || th.name : th.name
  }

  function applyThemeDefaults(nextThemeId: string) {
    townSound.click()
    themeId.value = nextThemeId
    const found = store.themes.find((t) => t.id === nextThemeId)
    townName.value = found?.name || store.copy.lobbyTownNameDefault
    seed.value = found?.default_seed || randomSeedCode()
    if (found?.defaultTopology) {
      hd2dTopology.value = found.defaultTopology
    } else {
      hd2dTopology.value = 'river_valley'
    }
    if (found?.defaultScenarioKind) {
      scenarioKind.value = found.defaultScenarioKind
    } else {
      scenarioKind.value = 'mystery'
    }
    loadDefaultCastForTheme(nextThemeId)
    const matchingSkin = store.wardrobe.find((w) => w.worldId === nextThemeId) ?? store.wardrobe[0]
    if (matchingSkin) {
      loadHeroSprite(matchingSkin.spriteSheetUrl, matchingSkin.portraitUrl)
      if (!playerAvatarUrl.value.startsWith('/api/town/custom-portraits/')) {
        playerAvatarUrl.value = matchingSkin.portraitUrl
      }
    }
  }

  return {
    skinGalleryThemes,
    filteredWardrobeSkins,
    openSkinGallery,
    selectWardrobeSkin,
    skinWorldDisplayName,
    applyThemeDefaults,
  }
}
