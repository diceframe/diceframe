import { onBeforeUnmount, onMounted } from 'vue'
import { useWizardState } from './useWizardState'
import { useWizardPreview } from './useWizardPreview'
import { useWizardHero } from './useWizardHero'
import { useWizardCast } from './useWizardCast'
import { useWizardTheme } from './useWizardTheme'
import { useWizardStory } from './useWizardStory'
import { useWizardDraft } from './useWizardDraft'

export function useNewTownWizard(props: { initialThemeId?: string }, emitCreated: (townId: string) => void) {
  const state = useWizardState()
  const preview = useWizardPreview(state)
  const hero = useWizardHero(state, preview)
  const cast = useWizardCast(state, {
    loadNpcSprite: preview.loadNpcSprite,
    copySprite21Prompt: hero.copySprite21Prompt,
  })
  const theme = useWizardTheme(state, {
    loadHeroSprite: preview.loadHeroSprite,
    loadNpcSprite: preview.loadNpcSprite,
    loadDefaultCastForTheme: cast.loadDefaultCastForTheme,
  })
  const story = useWizardStory(state)
  const draft = useWizardDraft(state, {
    applyThemeDefaults: theme.applyThemeDefaults,
    selectOrigin: hero.selectOrigin,
    onCreated: emitCreated,
  })

  onMounted(async () => {
    state.playerName.value = state.store.copy.wizardPlayerNameDefault
    await state.store.refreshWardrobe()
    void state.store.refreshDfBridges()
    void state.store.refreshAssetLibrary()
    void state.store.refreshDfAdventures()
    void state.store.refreshMapTemplates()
    const firstTheme =
      (props.initialThemeId && state.store.themes.some((t) => t.id === props.initialThemeId)
        ? props.initialThemeId
        : state.store.themes[0]?.id) || 'qingyun'
    theme.applyThemeDefaults(firstTheme)
    preview.startHeroAnimation()
  })

  onBeforeUnmount(() => {
    preview.stopHeroAnimation()
  })

  return { ...state, ...preview, ...hero, ...cast, ...theme, ...story, ...draft }
}

export type WizardApi = ReturnType<typeof useNewTownWizard>
