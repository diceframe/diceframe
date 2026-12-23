import { computed, ref } from 'vue'
import { useTownStore } from '../store'
import type {
  PlayerOrigin,
  TownAvatarStats,
  TownCastDraft,
  TownCustomLoreEntry,
  TownRuleSystem,
  TownScenarioKind,
  TownStoryteller,
} from '../types'
import type { LoreDrawerKind, StudioTab } from './wizardConstants'

export function useWizardState() {
  const store = useTownStore()

  const activeTab = ref<StudioTab>('mode')

  // Tab 1: HD-2D World Theme, Topology, Seed, Opening Atmosphere & Style
  const themeId = ref('qingyun')
  const townName = ref('')
  const atmosphereId = ref('morning_sun')
  const artStylePreset = ref('watercolor_rpg')
  const artStyleCustomPrompt = ref('')
  const doomTicks = ref<number>(0)
  const useTokenMode = ref(false)
  const generatingArt = ref(false)

  // Tab 2: Full Editable Town Roster (Edit/Delete/Add/Clear/AI-Generate/Portrait/Sprite)
  const castList = ref<TownCastDraft[]>([])
  const editingNpcId = ref('')
  const generatingNpc = ref(false)
  const uploadingNpcPortrait = ref(false)
  const uploadingNpcSprite = ref(false)
  const showDfCardPicker = ref(false)
  const dfCardQuery = ref('')
  const showNpcTemplatePicker = ref(false)
  const npcTplTab = ref<'builtin' | 'df'>('builtin')
  const npcTplWorldFilter = ref<string>('all')
  const npcTplQuery = ref('')

  // Tab 3: Scenario & 4-Source Worldbook
  const scenarioSource = ref<'builtin' | 'custom' | 'df_adventure'>('builtin')
  const scenarioPrompt = ref('')
  const customScenarioTitle = ref('')
  const customScenarioHook = ref('')
  const customScenarioPhases = ref<string[]>([])
  const selectedAdventureId = ref('')
  const generatingScenario = ref(false)

  const customLoreEntries = ref<TownCustomLoreEntry[]>([])
  const activeLoreDrawer = ref<LoreDrawerKind>('none')
  const loreTitle = ref('')
  const loreKeywords = ref('')
  const loreBody = ref('')
  const loreAiTopic = ref('')
  const generatingLore = ref(false)
  const selectedLorebooks = ref<string[]>([])

  // Left Stage & Avatar Customization
  const playerName = ref('')
  const origin = ref<PlayerOrigin>('farmer')
  const avatarStats = ref<TownAvatarStats>({ perception: 3, insight: 2, persuasion: 2, stealth: 2 })
  const selectedSkinUrl = ref('')
  const playerAvatarUrl = ref('')
  const uploadingHeroPortrait = ref(false)
  const uploadingHeroSprite = ref(false)
  const heroArtExtra = ref('')
  const npcArtExtras = ref<Record<string, string>>({})

  const activeNpcArtExtra = computed({
    get: () => (editingNpc.value ? npcArtExtras.value[editingNpc.value.id] ?? '' : ''),
    set: (val: string) => {
      if (!editingNpc.value) return
      npcArtExtras.value = { ...npcArtExtras.value, [editingNpc.value.id]: val }
    },
  })

  // Tab 4: Fate Seed, Storyteller, Scenario Rule Engine & Real Rule System
  const seed = ref('QINGYUN-771')
  const ruleSystem = ref<TownRuleSystem>('d20')
  const storyteller = ref<TownStoryteller>('dramatic')
  const scenarioKind = ref<TownScenarioKind>('mystery')
  const hd2dTopology = ref('river_valley')
  const selectedMapTemplateId = ref('')
  const submitting = ref(false)

  // Live Animated 21-Frame Hero & Resident Canvases
  const heroCanvas = ref<HTMLCanvasElement | null>(null)
  const npcCanvas = ref<HTMLCanvasElement | null>(null)

  // Visual skin gallery modal (hover-to-animate live sprite picker for both Hero & NPCs)
  const skinGalleryOpen = ref(false)
  const skinGalleryTarget = ref<'hero' | 'npc'>('hero')
  const skinGalleryWorld = ref<string>('all')

  const activeThemeObj = computed(() => store.themes.find((t) => t.id === themeId.value) ?? store.themes[0] ?? null)

  const activeAtmosphere = computed(
    () => store.copy.v4.openingAtmospheres.find((a) => a.id === atmosphereId.value) ?? store.copy.v4.openingAtmospheres[0],
  )

  const orderedWardrobe = computed(() => {
    const list = [...store.wardrobe]
    list.sort((a, b) => (a.worldId === themeId.value ? 0 : 1) - (b.worldId === themeId.value ? 0 : 1))
    return list
  })

  const editingNpc = computed(() => castList.value.find((n) => n.id === editingNpcId.value) ?? null)

  return {
    store,
    activeTab,
    themeId,
    townName,
    atmosphereId,
    artStylePreset,
    artStyleCustomPrompt,
    doomTicks,
    useTokenMode,
    generatingArt,
    castList,
    editingNpcId,
    generatingNpc,
    uploadingNpcPortrait,
    uploadingNpcSprite,
    showDfCardPicker,
    dfCardQuery,
    showNpcTemplatePicker,
    npcTplTab,
    npcTplWorldFilter,
    npcTplQuery,
    scenarioSource,
    scenarioPrompt,
    customScenarioTitle,
    customScenarioHook,
    customScenarioPhases,
    selectedAdventureId,
    generatingScenario,
    customLoreEntries,
    activeLoreDrawer,
    loreTitle,
    loreKeywords,
    loreBody,
    loreAiTopic,
    generatingLore,
    selectedLorebooks,
    playerName,
    origin,
    avatarStats,
    selectedSkinUrl,
    playerAvatarUrl,
    uploadingHeroPortrait,
    uploadingHeroSprite,
    heroArtExtra,
    npcArtExtras,
    activeNpcArtExtra,
    seed,
    ruleSystem,
    storyteller,
    scenarioKind,
    hd2dTopology,
    selectedMapTemplateId,
    submitting,
    heroCanvas,
    npcCanvas,
    skinGalleryOpen,
    skinGalleryTarget,
    skinGalleryWorld,
    activeThemeObj,
    activeAtmosphere,
    orderedWardrobe,
    editingNpc,
  }
}

export type WizardState = ReturnType<typeof useWizardState>
