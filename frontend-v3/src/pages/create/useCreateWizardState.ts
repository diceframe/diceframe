import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import type { GeneratedWorldPreview, LaunchMode } from './CreateStep1World.vue'
import type { LorebookPolicy } from './CreateCatalogPickers.vue'
import type CreatePartyStep from './CreatePartyStep.vue'
import type { PartyDraft } from './CreatePartyStep.vue'
import type { CharacterCard, LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { peekApiCache } from '@/api/client'
import { useAdventureSelection } from '@/features/create/adventureSelection'
import { useCreationPreview } from '@/features/create/useCreationPreview'
import { defaultCardControl } from '@/features/create/cardControl'
import { GAL_RULE_ID } from '@/features/create/galMode'
import type { RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleTitle } from '@/lib/ruleDisplay'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'

export type CreateWizardState = ReturnType<typeof useCreateWizardState>

export function useCreateWizardState() {
  const route = useRoute()
  const { locale, t } = useAppLocale()
  const gamesStore = useGamesStore()
  const settingsStore = useSettingsStore()

  const gameLanguage = ref<string>(locale.value)
  const cachedRules = peekApiCache<{ rules?: RuleSummary[] }>(`/rules?language=${encodeURIComponent(gameLanguage.value)}`) || peekApiCache<{ rules?: RuleSummary[] }>('/rules')
  const cachedWorlds = peekApiCache<{ templates?: WorldSummary[]; worlds?: WorldSummary[] }>(`/world-templates?language=${encodeURIComponent(gameLanguage.value)}`) || peekApiCache<{ templates?: WorldSummary[]; worlds?: WorldSummary[] }>('/world-templates')
  const cachedCards = peekApiCache<{ cards?: CharacterCard[] }>('/character-cards')

  const step = ref<1 | 2 | 3>(1)
  const launchMode = ref<LaunchMode>('template')
  const rules = ref<RuleSummary[]>(cachedRules?.rules || [])
  const worlds = ref<WorldSummary[]>(cachedWorlds?.templates || cachedWorlds?.worlds || [])
  const worldLorebooks = ref<LorebookCard[]>([])
  const allLorebooks = ref<LorebookCard[]>([])
  const cards = ref<CharacterCard[]>(cachedCards?.cards || [])

  const loading = ref(!(rules.value.length && worlds.value.length))
  const loadError = ref('')
  const catalogueReady = ref(Boolean(rules.value.length && worlds.value.length))
  const catalogueSettled = ref(false)
  const hasSavedDraft = ref(false)
  const starterOpen = ref(false)
  const isNewcomer = computed(() => gamesStore.loaded && gamesStore.games.length === 0)
  const showStarterSection = computed(() => starterOpen.value || (
    isNewcomer.value
    && !hasSavedDraft.value
    && !route.query.adventure
    && !route.query.adventure_id
    && !route.query.module_id
    && !route.query.seed
  ))
  const creating = ref(false)
  const craftingWorld = ref(false)
  const craftingRule = ref(false)

  const selectedWorldId = ref('')
  const adventureWorldId = ref('')
  const templateWorldName = ref('')
  const templateWorldDesc = ref('')
  const customWorldName = ref('')
  const customWorldDesc = ref('')
  const generatedWorldId = ref('')
  const generatedWorldPreview = ref<GeneratedWorldPreview | null>(null)
  const adventureWorldName = ref('')
  const adventureWorldDesc = ref('')

  const selectedRuleId = ref('')
  const lorebookPolicy = ref<LorebookPolicy>('world_default')
  const selectedLorebookIds = ref<string[]>([])
  // Transient per-session exclusions under 'world_default' (not persisted; refreshing restores all defaults)
  const excludedDefaultLorebookIds = ref<string[]>([])
  const aiSeed = ref('')
  const seedCode = ref('')
  const creatingFromSeed = ref(false)

  const soloMode = ref(true)
  const playerRollMode = ref<string | number>('self')
  const openRoom = ref(false)
  const roomPassword = ref('')
  const party = ref<PartyDraft[]>([
    { id: 'seat-1', character_name: '', race: '', class: '', background: '', control: defaultCardControl(0) },
  ])
  const importEmbeddedLore = ref(true)
  const ruleBuilder = ref<RuleBuilderDiscovery>({ supported: false, quickPresets: [], genericChoices: null })

  const difficulty = ref<'easy' | 'standard' | 'hard'>('standard')
  const narrativePerspective = ref<'auto' | 'immersive' | 'third_person'>('auto')
  const storyMode = ref<'prose' | 'dialogue'>('prose')
  const advancementMode = ref<'milestone' | 'xp'>('milestone')
  const advancementAuthority = ref<'ai_gm' | 'gm'>('ai_gm')
  const gmStyleFollowWorld = ref(true)
  const gmTone = ref('')
  const gmVerbosity = ref('normal')
  const gmPace = ref('normal')
  const gmCustomInstructions = ref('')
  const coverFileName = ref('')
  const coverBase64 = ref('')
  const coverPreview = ref('')
  const mapBackgroundChoice = ref('auto')
  const mapBackgroundFile = ref<File | null>(null)
  const mapBackgroundFileName = ref('')
  const bindQqGroup = ref(false)

  const launchSuccessModal = ref({ open: false, password: '', gameKey: '' })
  const reviewModal = ref({ open: false, seatIndex: -1, sourceRuleName: '', pendingCreate: false })
  const partyStepRef = ref<InstanceType<typeof CreatePartyStep> | null>(null)
  const requiresAuthoritativeRule = computed(() => Boolean(ruleBuilder.value.supported && !ruleBuilder.value.genericChoices))

  const isGalRule = computed(() => selectedRuleId.value === GAL_RULE_ID)
  const selectedRule = computed(() => rules.value.find(r => r.rule_id === selectedRuleId.value) || null)
  const isDicelessRule = computed(() => {
    if (isGalRule.value) return true
    const caps = selectedRule.value?.ruleset_runtime?.capabilities as Record<string, unknown> | undefined
    if (caps?.narrative_checks) return false
    const dice = String(selectedRule.value?.dice_system || selectedRule.value?.dice || '').toLowerCase()
    return dice === 'none' || selectedRule.value?.experience?.dice_hint_key === 'none'
  })
  const supportsAdventurePackages = computed(() => {
    const formats = (selectedRule.value?.ruleset_runtime?.capabilities as Record<string, unknown> | undefined)?.adventure_formats
    return Array.isArray(formats) && formats.length > 0
  })
  const supportsAdvancement = computed(() => {
    const caps = selectedRule.value?.ruleset_runtime?.capabilities
    return Boolean(
      caps?.character_lifecycle === 'rules_aware'
      || caps?.character_builder === 'professional'
      || caps?.advancement
      || caps?.level_up
      || caps?.character_advancement,
    )
  })
  const adventureActive = computed(() => launchMode.value === 'adventure')

  const adventureSelection = useAdventureSelection({
    rule: selectedRuleId,
    world: adventureWorldId,
    language: gameLanguage,
    active: adventureActive,
    supported: supportsAdventurePackages,
    worlds,
    setRule: (id) => { selectedRuleId.value = id },
  })
  const {
    catalogue: adventureCatalogue,
    selectedKey: adventureSelectedKey,
    selectedAdventure,
    issue: adventureIssue,
    ready: adventureReady,
    loading: adventureLoading,
    bindingPayload: adventureBindingPayload,
  } = adventureSelection

  const worldIdOf = (w: WorldSummary) => String(w.world_id || w.id || '')
  const recommendedWorldId = computed(() => selectedAdventure.value?.recommended_world_id || '')
  const recommendedWorldInstalled = computed(() => Boolean(recommendedWorldId.value && worlds.value.some(w => worldIdOf(w) === recommendedWorldId.value)))
  const moduleWorldId = computed(() => {
    const adv = selectedAdventure.value
    return adv && launchMode.value === 'adventure' ? `module_${adv.source_id || 'pack'}_${adv.adventure_id}`.replace(/[\\/:*?"<>|]+/g, '_') : ''
  })
  const moduleWorldApplies = computed(() => Boolean(
    catalogueReady.value && moduleWorldId.value && selectedAdventure.value?.world_policy !== 'fixed' && !recommendedWorldInstalled.value,
  ))

  const activeWorldName = computed({
    get: () => launchMode.value === 'custom' ? customWorldName.value : launchMode.value === 'adventure' ? adventureWorldName.value : templateWorldName.value,
    set: (v: string) => {
      if (launchMode.value === 'custom') customWorldName.value = v
      else if (launchMode.value === 'adventure') adventureWorldName.value = v
      else templateWorldName.value = v
    },
  })
  const activeWorldDesc = computed({
    get: () => launchMode.value === 'custom' ? customWorldDesc.value : launchMode.value === 'adventure' ? adventureWorldDesc.value : templateWorldDesc.value,
    set: (v: string) => {
      if (launchMode.value === 'custom') customWorldDesc.value = v
      else if (launchMode.value === 'adventure') adventureWorldDesc.value = v
      else templateWorldDesc.value = v
    },
  })

  const activeWorldId = computed(() => {
    if (launchMode.value === 'adventure') return adventureWorldId.value || (recommendedWorldInstalled.value ? recommendedWorldId.value : '')
    if (launchMode.value === 'custom') return generatedWorldId.value
    return selectedWorldId.value
  })
  const hasWorldDefaultLore = computed(() => Boolean(activeWorldId.value) && launchMode.value !== 'seed')
  const aiConfigured = computed(() => settingsStore.hasConfiguredProvider)
  const displayedLorebooks = computed(() => (hasWorldDefaultLore.value && lorebookPolicy.value === 'world_default' ? worldLorebooks.value : (allLorebooks.value.length ? allLorebooks.value : worldLorebooks.value)))
  const canAdvanceStep1 = computed(() => {
    if (launchMode.value === 'seed') return Boolean(seedCode.value.trim())
    if (!selectedRuleId.value) return false
    if (launchMode.value === 'adventure') return adventureReady.value && Boolean(activeWorldName.value.trim() || selectedAdventure.value?.name)
    return Boolean(activeWorldName.value.trim())
  })
  const loreSummaryLabel = computed(() => {
    if (lorebookPolicy.value === 'world_default') {
      const total = worldLorebooks.value.length
      const active = worldLorebooks.value.filter(b => !excludedDefaultLorebookIds.value.includes(b.id)).length
      return excludedDefaultLorebookIds.value.length && total ? `${t('lorePolicyWorldDefault')} (${active}/${total})` : t('lorePolicyWorldDefault')
    }
    return lorebookPolicy.value === 'blank' ? t('lorePolicyBlank') : `${t('lorePolicyCustom')} (${selectedLorebookIds.value.length})`
  })
  const reviewSeat = computed(() => (reviewModal.value.seatIndex >= 0 ? party.value[reviewModal.value.seatIndex] || null : null))
  const activeRuleDisplayName = computed(() => (selectedRule.value ? resolveRuleTitle(selectedRule.value as unknown as Record<string, unknown>, locale.value, selectedRuleId.value) : (selectedRuleId.value || '')))
  const requestedModuleIds = computed(() => {
    const out = new Set<string>()
    const qMod = typeof route.query.module_id === 'string' ? route.query.module_id.trim() : ''
    if (qMod) out.add(qMod)
    // Plugin adventure owner is supplied via adventure_source_id (owner_package_id)
    // and must NOT also appear in module_selection.requested.
    const adv = selectedAdventure.value
    if (adv?.source_kind === 'plugin' && adv.source_id) {
      out.delete(String(adv.source_id).trim())
    }
    return [...out].filter(Boolean).sort()
  })
  const creationPreview = useCreationPreview({
    ruleId: selectedRuleId,
    worldId: activeWorldId,
    adventureId: computed(() => String(selectedAdventure.value?.adventure_id || '')),
    adventureSourceKind: computed(() => String(selectedAdventure.value?.source_kind || '')),
    adventureSourceId: computed(() => String(selectedAdventure.value?.source_id || '')),
    requestedModules: requestedModuleIds,
    language: gameLanguage,
    // Still obeys server-side explicit_create_enabled; never forces creation on.
    explicitCreateEnabled: true,
  })

  return {
    route,
    gameLanguage,
    step,
    launchMode,
    rules,
    worlds,
    worldLorebooks,
    allLorebooks,
    cards,
    loading,
    loadError,
    catalogueReady,
    catalogueSettled,
    hasSavedDraft,
    starterOpen,
    isNewcomer,
    showStarterSection,
    creating,
    craftingWorld,
    craftingRule,
    selectedWorldId,
    adventureWorldId,
    templateWorldName,
    templateWorldDesc,
    customWorldName,
    customWorldDesc,
    generatedWorldId,
    generatedWorldPreview,
    adventureWorldName,
    adventureWorldDesc,
    selectedRuleId,
    lorebookPolicy,
    selectedLorebookIds,
    excludedDefaultLorebookIds,
    aiSeed,
    seedCode,
    creatingFromSeed,
    soloMode, playerRollMode,
    openRoom,
    roomPassword,
    party,
    importEmbeddedLore,
    ruleBuilder,
    difficulty,
    narrativePerspective,
    storyMode,
    advancementMode,
    advancementAuthority,
    gmStyleFollowWorld,
    gmTone,
    gmVerbosity,
    gmPace,
    gmCustomInstructions,
    coverFileName,
    coverBase64,
    coverPreview,
    mapBackgroundChoice,
    mapBackgroundFile,
    mapBackgroundFileName,
    bindQqGroup,
    launchSuccessModal,
    reviewModal,
    partyStepRef,
    requiresAuthoritativeRule,
    isGalRule,
    isDicelessRule,
    selectedRule,
    supportsAdventurePackages,
    supportsAdvancement,
    adventureActive,
    adventureSelection,
    adventureCatalogue,
    adventureSelectedKey,
    selectedAdventure,
    adventureIssue,
    adventureReady,
    adventureLoading,
    adventureBindingPayload,
    worldIdOf,
    recommendedWorldId,
    recommendedWorldInstalled,
    moduleWorldId,
    moduleWorldApplies,
    activeWorldName,
    activeWorldDesc,
    activeWorldId,
    hasWorldDefaultLore,
    aiConfigured,
    displayedLorebooks,
    canAdvanceStep1,
    loreSummaryLabel,
    reviewSeat,
    activeRuleDisplayName,
    requestedModuleIds,
    creationPreview,
  }
}
