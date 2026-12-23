<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertTriangle, ArrowLeft, ArrowRight, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import CreateCardReviewModal from './CreateCardReviewModal.vue'
import type { LorebookPolicy } from './CreateCatalogPickers.vue'
import CreateLaunchSuccessModal from './CreateLaunchSuccessModal.vue'
import CreatePartyStep, { type PartyDraft } from './CreatePartyStep.vue'
import CreatePrefsStep from './CreatePrefsStep.vue'
import { useCreatePageGuide } from './useCreatePageGuide'
import CreateStep1World, { type GeneratedWorldPreview, type LaunchMode } from './CreateStep1World.vue'
import CreateWizardRail from './CreateWizardRail.vue'
import QuickStarterCards from '@/features/create/QuickStarterCards.vue'
import { errorMessage, peekApiCache } from '@/api/client'
import { catalogApi, charactersApi, gamesApi, generationApi, lorebookApi } from '@/api/endpoints'
import { mapBackgroundSelection, uploadMapBackground, validateMapBackgroundFile } from '@/api/mapBackgrounds'
import { fileToBase64 } from '@/api/sceneImages'
import { fileToRawBase64 } from '@/lib/browser'
import type { CharacterCard, LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { launchTargetFromQuery, useAdventureSelection } from '@/features/create/adventureSelection'
import { cardControlAt, cycleCardControl, defaultCardControl, removeCardControl, syncCardControls } from '@/features/create/cardControl'
import { buildCanonicalBookBindings, buildCreateGamePayload, buildSeatPlayerPayload, canonicalHasCompatibleRule, cardHasCompatibleAuth, clearCreateWizardDraft, extractGeneratedWorldResult, hydrateSeatFromCard } from '@/features/create/createDraftStorage'
import { attachAiSeatSettings } from '@/features/create/createAiSeat'
import { GAL_RULE_ID, galCreateIsConsistent, galLinkageForActiveRule } from '@/features/create/galMode'
import { roomPasswordProblem, roomPasswordProblemMessage } from '@/features/create/roomPassword'
import { applyGameDefaultsConfig, restoreCreateWizardDraftToRefs, useCreatePersistence } from '@/features/create/useCreatePersistence'
import { useCreateWizardDraftGuard } from './useCreateWizardGuard'
import { finalizeAuthoritativeCharacter, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleTitle } from '@/lib/ruleDisplay'
import { useBotAdapterStatus } from '@/composables/useBotAdapterStatus'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const gamesStore = useGamesStore()
const settingsStore = useSettingsStore()
const toast = useToastStore()
const { installed: botAdapterInstalled, ready: botAdapterReady, name: botAdapterName } = useBotAdapterStatus()
useCreatePageGuide()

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
const hasSavedDraft = ref(false)
const starterOpen = ref(false)
const isNewcomer = computed(() => gamesStore.loaded && gamesStore.games.length === 0)
const showStarterSection = computed(() => starterOpen.value || (isNewcomer.value && !hasSavedDraft.value && !route.query.adventure))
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
const wizardSnapshot = () => JSON.stringify([step.value, launchMode.value, selectedWorldId.value, adventureWorldId.value, templateWorldName.value, templateWorldDesc.value, customWorldName.value, customWorldDesc.value, generatedWorldId.value, adventureSelectedKey.value, adventureWorldName.value, adventureWorldDesc.value, selectedRuleId.value, lorebookPolicy.value, selectedLorebookIds.value, excludedDefaultLorebookIds.value, gameLanguage.value, difficulty.value, narrativePerspective.value, storyMode.value, gmStyleFollowWorld.value, gmTone.value, gmVerbosity.value, gmPace.value, gmCustomInstructions.value, advancementMode.value, advancementAuthority.value, soloMode.value, openRoom.value, roomPassword.value, mapBackgroundChoice.value, mapBackgroundFileName.value, coverFileName.value, importEmbeddedLore.value, party.value, aiSeed.value, seedCode.value, bindQqGroup.value])
const wizardDraftGuard = useCreateWizardDraftGuard(wizardSnapshot, catalogueReady)

const launchSuccessModal = ref({ open: false, password: '', gameKey: '' })
const reviewModal = ref({ open: false, seatIndex: -1, sourceRuleName: '', pendingCreate: false })
const partyStepRef = ref<InstanceType<typeof CreatePartyStep> | null>(null)
const requiresAuthoritativeRule = computed(() => Boolean(ruleBuilder.value.supported && !ruleBuilder.value.genericChoices))

const isGalRule = computed(() => selectedRuleId.value === GAL_RULE_ID)
const selectedRule = computed(() => rules.value.find(r => r.rule_id === selectedRuleId.value) || null)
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
function navigateBack() {
  const returnTo = String(route.query.return_to || '')
  const studioProject = typeof route.query.studio === 'string' ? route.query.studio.trim() : ''
  if (returnTo === 'studio' && studioProject) void router.push({ name: 'creator-studio', params: { projectId: studioProject } })
  else if (returnTo === 'library') void router.push({ name: 'library' })
  else void router.push({ name: 'overview' })
}
function revokeCoverPreview() {
  if (coverPreview.value.startsWith('blob:')) URL.revokeObjectURL(coverPreview.value)
  coverPreview.value = ''
}
function syncPartyControls() {
  const normalized = syncCardControls(party.value.length, party.value.map(s => s.control))
  party.value.forEach((seat, idx) => { seat.control = normalized[idx]! })
}
function cardNeedsReview(seat: PartyDraft, disc: RuleBuilderDiscovery): boolean {
  if (!seat.card_id || seat.conversionDecision || canonicalHasCompatibleRule(seat.ruleset_character, selectedRuleId.value)) return false
  const card = cards.value.find(c => String(c.card_id || c.id) === seat.card_id)
  if (!card) return false
  const mismatch = Boolean(card.rule_id && selectedRuleId.value && String(card.rule_id) !== selectedRuleId.value)
  return mismatch || (disc.supported && !cardHasCompatibleAuth(card, selectedRuleId.value))
}

const { discoverRuleBuilderCached, loadWorldLorebooksCached, invalidateWorldLorebooks, scheduleDraftSave } = useCreatePersistence()
async function syncRuleBuilder() {
  if (!selectedRuleId.value) { ruleBuilder.value = { supported: false, quickPresets: [], genericChoices: null }; return }
  ruleBuilder.value = await discoverRuleBuilderCached(selectedRuleId.value, gameLanguage.value)
  const validPresetIds = new Set(ruleBuilder.value.quickPresets.map(p => p.id))
  const defaultPreset = !ruleBuilder.value.genericChoices ? ruleBuilder.value.quickPresets[0]?.id : undefined
  for (const seat of party.value) {
    if (seat.preset_id && !validPresetIds.has(seat.preset_id)) seat.preset_id = undefined
    if (seat.card_id) seat.conversionDecision = undefined
    if (defaultPreset && !seat.card_id && !seat.preset_id && !canonicalHasCompatibleRule(seat.ruleset_character, selectedRuleId.value)) {
      seat.preset_id = defaultPreset
    }
  }
}
async function loadWorldLorebooks(worldId: string) {
  if (!worldId) { worldLorebooks.value = []; return }
  try {
    const list = await loadWorldLorebooksCached(worldId)
    if (activeWorldId.value === worldId) worldLorebooks.value = list
  } catch {
    if (activeWorldId.value === worldId) worldLorebooks.value = []
  }
}
async function loadAllLorebooks() {
  try { const res = await lorebookApi.books(undefined, true); allLorebooks.value = res.books || res.lorebooks || [] } catch { allLorebooks.value = [] }
}
function switchLaunchMode(next: LaunchMode) {
  launchMode.value = next
  if (next === 'seed') { step.value = 1; return }
  const targetWorldId = next === 'adventure'
    ? (adventureWorldId.value || (recommendedWorldInstalled.value ? recommendedWorldId.value : ''))
    : next === 'custom'
      ? generatedWorldId.value
      : selectedWorldId.value
  lorebookPolicy.value = targetWorldId ? 'world_default' : 'blank'
  excludedDefaultLorebookIds.value = []
  if (targetWorldId) void loadWorldLorebooks(targetWorldId)
  else if (!allLorebooks.value.length) void loadAllLorebooks()
}
function selectWorldTemplate(w: WorldSummary) {
  const id = worldIdOf(w)
  const rec = w as Record<string, unknown>
  selectedWorldId.value = id
  templateWorldName.value = String(w.name || w.world_name || id)
  templateWorldDesc.value = String(w.description || '')
  lorebookPolicy.value = 'world_default'
  selectedLorebookIds.value = []
  excludedDefaultLorebookIds.value = []
  const defRule = String(rec.default_rule || rec.recommended_rule || rec.rule_id || rec.default_rule_id || '')
  if (defRule && rules.value.some(r => r.rule_id === defRule)) selectedRuleId.value = defRule
}
async function handleSelectAdventure(key: string) {
  adventureWorldId.value = ''
  await adventureSelection.selectAdventure(key, rules.value)
  const adv = selectedAdventure.value
  if (adv) {
    adventureWorldName.value = String(adv.title || adv.name || adv.adventure_id)
    adventureWorldDesc.value = String(adv.opening_prompt || adv.summary || adv.description || '')
    const boundWorld = adventureWorldId.value || (recommendedWorldInstalled.value ? recommendedWorldId.value : '')
    excludedDefaultLorebookIds.value = []
    if (boundWorld) {
      lorebookPolicy.value = 'world_default'
      void loadWorldLorebooks(boundWorld)
    } else {
      lorebookPolicy.value = 'blank'
      worldLorebooks.value = []
    }
  }
}

function toggleLorebook(id: string) {
  selectedLorebookIds.value = selectedLorebookIds.value.includes(id) ? selectedLorebookIds.value.filter(x => x !== id) : [...selectedLorebookIds.value, id]
}
function excludeDefaultLorebook(id: string) {
  if (!excludedDefaultLorebookIds.value.includes(id)) excludedDefaultLorebookIds.value = [...excludedDefaultLorebookIds.value, id]
}
function updateSeat(index: number, patch: Partial<PartyDraft>) {
  if (party.value[index]) Object.assign(party.value[index], patch)
}
async function refreshCardsList() {
  try { cards.value = (await charactersApi.listCards()).cards || [] } catch { /* ignore */ }
}

async function aiCraftWorld() {
  const prompt = (aiSeed.value || customWorldName.value || customWorldDesc.value).trim()
  if (!prompt) return
  craftingWorld.value = true
  try {
    const res = await generationApi.generateWorld(prompt, gameLanguage.value, selectedRuleId.value)
    if (res.ok === false || res.error) throw new Error(res.error || t('requestFailed'))
    const parsed = extractGeneratedWorldResult(res)
    generatedWorldId.value = parsed.worldId
    if (parsed.worldName) customWorldName.value = parsed.worldName
    if (parsed.combinedDesc) customWorldDesc.value = parsed.combinedDesc
    generatedWorldPreview.value = parsed.preview
    invalidateWorldLorebooks(parsed.worldId)
    if (parsed.worldId) {
      lorebookPolicy.value = 'world_default'
      void loadWorldLorebooks(parsed.worldId)
    }
    void loadAllLorebooks()
    toast.success(t('aiGenerateWorld'))
  } catch (err) { toast.error(errorMessage(err)) } finally { craftingWorld.value = false }
}

async function aiCraftRule() {
  const prompt = (aiSeed.value || customWorldDesc.value || customWorldName.value).trim()
  if (!prompt) return
  craftingRule.value = true
  try {
    const res = await generationApi.generateRule(prompt, gameLanguage.value, selectedRuleId.value)
    if (res.ok === false || res.error) throw new Error(res.error || t('requestFailed'))
    const rList = await catalogApi.rules(gameLanguage.value)
    rules.value = rList.rules || []
    if (res.rule_id) selectedRuleId.value = res.rule_id
    toast.success(t('createCustomRule'))
  } catch (err) { toast.error(errorMessage(err)) } finally { craftingRule.value = false }
}

function addSeat() {
  const preset_id = requiresAuthoritativeRule.value ? ruleBuilder.value.quickPresets[0]?.id : undefined
  party.value.push({ id: `seat-${Date.now().toString(36)}`, character_name: '', race: '', class: '', background: '', ...(preset_id ? { preset_id } : {}), control: defaultCardControl(party.value.length) })
  syncPartyControls()
}

function removeSeat(index: number) {
  if (party.value.length <= 1 || index < 0 || index >= party.value.length) return
  const nextControls = removeCardControl(party.value.map(s => s.control), index)
  party.value.splice(index, 1)
  party.value.forEach((seat, i) => { seat.control = nextControls[i]! })
}

function cycleSeatControl(index: number) {
  const nextControls = cycleCardControl(party.value.map(s => s.control), index)
  party.value.forEach((seat, i) => { seat.control = nextControls[i]! })
}

function openReviewForSeat(index: number, pendingCreate = false) {
  const seat = party.value[index]
  if (!seat) return
  const card = seat.card_id ? cards.value.find(c => String(c.card_id || c.id) === seat.card_id) : null
  reviewModal.value = { open: true, seatIndex: index, sourceRuleName: String(card?.rule_name || card?.rule_id || t('unboundRule')), pendingCreate }
}

function applyCardToSeat(index: number, cardId: string) {
  const seat = party.value[index]
  if (!seat) return
  const card = cards.value.find(c => String(c.card_id || c.id) === cardId)
  seat.card_id = cardId || undefined
  seat.conversionDecision = undefined
  if (!card) return
  hydrateSeatFromCard(seat, card, selectedRuleId.value)
  if (cardNeedsReview(seat, ruleBuilder.value)) openReviewForSeat(index, false)
}

function onReviewConvert(presetId: string) {
  const { seatIndex, pendingCreate } = reviewModal.value
  if (seatIndex >= 0 && party.value[seatIndex]) {
    party.value[seatIndex].preset_id = presetId
    party.value[seatIndex].conversionDecision = 'preset'
  }
  reviewModal.value.open = false
  if (pendingCreate) void createGame()
}

function onReviewKeep() {
  const { seatIndex, pendingCreate } = reviewModal.value
  if (seatIndex >= 0 && party.value[seatIndex]) party.value[seatIndex].conversionDecision = 'keep'
  reviewModal.value.open = false
  if (pendingCreate) void createGame()
}

async function onReviewOpenBuilder() {
  const idx = reviewModal.value.seatIndex
  reviewModal.value.open = false
  step.value = 2
  await nextTick()
  if (idx >= 0) partyStepRef.value?.openSeatEditor(idx, 'builder')
}

async function handleImportStCard(file: File) {
  try {
    const res = await charactersApi.importCards({
      file_name: file.name,
      file_data: await fileToRawBase64(file),
      target: 'character_card',
      include_character_book: importEmbeddedLore.value,
      ...(launchMode.value === 'template' && selectedWorldId.value ? { world_id: selectedWorldId.value } : {}),
    })
    cards.value = (await charactersApi.listCards()).cards || []
    const first = res.card || res.cards?.[0]
    if (first) {
      const nextIdx = party.value.length
      const nextSeat: PartyDraft = { id: `seat-${Date.now().toString(36)}`, character_name: file.name.replace(/\.[^.]+$/, ''), race: '', class: '', background: '', card_id: String(first.card_id || first.id || ''), control: defaultCardControl(nextIdx) }
      hydrateSeatFromCard(nextSeat, first, selectedRuleId.value)
      party.value.push(nextSeat)
      syncPartyControls()
      if (cardNeedsReview(party.value[nextIdx]!, ruleBuilder.value)) openReviewForSeat(nextIdx, false)
    }
    toast.success(t('importSuccess'))
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleCoverPick(file: File) {
  try {
    coverFileName.value = file.name
    coverBase64.value = await fileToBase64(file)
    revokeCoverPreview()
    coverPreview.value = URL.createObjectURL(file)
  } catch (err) { toast.error(errorMessage(err)) }
}

function handleMapBackgroundPick(file: File) {
  try { validateMapBackgroundFile(file); mapBackgroundFile.value = file; mapBackgroundFileName.value = file.name } catch { toast.error(t('mapBackgroundInvalidFile')) }
}

async function buildPlayersPayload(disc: RuleBuilderDiscovery): Promise<Array<Record<string, unknown>> | null> {
  const filled = party.value.filter(p => p.character_name.trim() || p.card_id || p.preset_id)
  const seats: PartyDraft[] = filled.length ? filled : [{ id: 'default-1', character_name: t('player'), race: '', class: '', background: '', control: defaultCardControl(0) }]
  const controls = syncCardControls(seats.length, seats.map(s => s.control))
  const out: Array<Record<string, unknown>> = []
  for (let idx = 0; idx < seats.length; idx += 1) {
    const p = seats[idx]!
    const control = cardControlAt(controls, idx)
    const charName = p.character_name.trim() || `${t('player')} ${idx + 1}`
    const matchedCard = p.card_id ? cards.value.find(c => String(c.card_id || c.id) === p.card_id) : null
    const hasAuth = canonicalHasCompatibleRule(p.ruleset_character, selectedRuleId.value) || cardHasCompatibleAuth(matchedCard, selectedRuleId.value)
    const requiresAuth = disc.supported && !disc.genericChoices
    const hasPresetPath = Boolean(p.preset_id) && (!p.card_id || p.conversionDecision === 'preset')
    if (p.card_id && !hasAuth && disc.supported && !p.conversionDecision) {
      const partyIdx = party.value.findIndex(item => item.id === p.id)
      if (partyIdx >= 0) { step.value = 2; openReviewForSeat(partyIdx, true); return null }
    }
    if (requiresAuth && !hasAuth && !hasPresetPath) {
      const partyIdx = Math.max(0, party.value.findIndex(item => item.id === p.id))
      step.value = 2
      openReviewForSeat(partyIdx, true)
      return null
    }
    const shouldFinalize = disc.supported && hasPresetPath && !canonicalHasCompatibleRule(p.ruleset_character, selectedRuleId.value)
    if (shouldFinalize && p.preset_id) {
      const finalized = await finalizeAuthoritativeCharacter(selectedRuleId.value, disc, { presetId: p.preset_id, name: charName, background: p.background.trim(), language: gameLanguage.value })
      if (finalized) { out.push({ ...attachAiSeatSettings(finalized, p.ai_seat, control), character_name: charName, ...(p.portrait ? { portrait: p.portrait } : {}) }); continue }
    }
    out.push(buildSeatPlayerPayload(p, matchedCard, selectedRuleId.value, control, charName))
  }
  return out
}

async function finishGameLaunch(gameKey: string, generatedPassword?: string) {
  clearCreateWizardDraft(); wizardDraftGuard.allowLeave()
  await gamesStore.load()
  toast.success(t('gameCreated'))
  if (gameKey) gamesStore.selectGame(gameKey)
  if (generatedPassword || (bindQqGroup.value && gameKey)) {
    launchSuccessModal.value = { open: true, password: generatedPassword || '', gameKey }
    return
  }
  void router.push(gameKey ? { name: 'play', query: { game: gameKey } } : '/overview')
}

function confirmLaunchSuccessModal() {
  const gk = launchSuccessModal.value.gameKey
  launchSuccessModal.value = { open: false, password: '', gameKey: '' }
  void router.push(gk ? { name: 'play', query: { game: gk } } : '/overview')
}

async function createFromSeed() {
  if (!seedCode.value.trim()) return
  creatingFromSeed.value = true
  try {
    const disc = selectedRuleId.value ? await discoverRuleBuilderCached(selectedRuleId.value, gameLanguage.value) : ruleBuilder.value
    const playersPayload = await buildPlayersPayload(disc)
    if (!playersPayload) return
    const res = await gamesApi.createFromSeed({
      seed_code: seedCode.value.trim(),
      solo: soloMode.value,
      players: playersPayload,
      language: gameLanguage.value,
      narrative_perspective: narrativePerspective.value,
      story_mode: storyMode.value,
    })
    if (res.ok === false || res.error) throw new Error(res.error || t('requestFailed'))
    if (res.game_key && coverBase64.value) {
      await gamesApi.setSceneImage(res.game_key, { file_data: coverBase64.value, file_name: coverFileName.value || 'cover.jpg' }).catch(() => null)
    }
    await finishGameLaunch(String(res.game_key || ''))
  } catch (err) { toast.error(errorMessage(err)) } finally { creatingFromSeed.value = false }
}

async function createGame() {
  if (launchMode.value === 'seed') { await createFromSeed(); return }
  if (!canAdvanceStep1.value) return
  creating.value = true
  try {
    const effectivePlayMode = isGalRule.value ? 'gal' : launchMode.value === 'adventure' ? 'adventure' : 'free'
    const effectiveSolo = isGalRule.value ? true : soloMode.value
    if (!galCreateIsConsistent(selectedRuleId.value, effectivePlayMode, effectiveSolo)) throw new Error(t('galSoloLockedHint'))
    if (launchMode.value === 'adventure' && !adventureReady.value) throw new Error(t(adventureIssue.value || 'adventureLaunchIncompatible'))
    if (!effectiveSolo && !openRoom.value) {
      const pwProblem = roomPasswordProblem(roomPassword.value)
      if (pwProblem) { const [key, params] = roomPasswordProblemMessage(pwProblem); throw new Error(t(key, params)) }
    }
    const disc = await discoverRuleBuilderCached(selectedRuleId.value, gameLanguage.value)
    const playersPayload = await buildPlayersPayload(disc)
    if (!playersPayload) return
    const selectedMapBackground = mapBackgroundFile.value ? await uploadMapBackground(mapBackgroundFile.value) : mapBackgroundSelection(mapBackgroundChoice.value)
    const nameTrim = activeWorldName.value.trim() || String(selectedAdventure.value?.name || '')
    const descTrim = activeWorldDesc.value.trim()
    const hasExcludedDefaultLore = lorebookPolicy.value === 'world_default' && excludedDefaultLorebookIds.value.length > 0
    const effectiveBookIds = hasExcludedDefaultLore
      ? worldLorebooks.value.filter(b => !excludedDefaultLorebookIds.value.includes(b.id)).map(b => b.id)
      : selectedLorebookIds.value
    const payload = buildCreateGamePayload({
      launchMode: launchMode.value, effectivePlayMode, effectiveSolo, nameTrim, descTrim,
      selectedRuleId: selectedRuleId.value, selectedWorldId: activeWorldId.value, generatedWorldId: generatedWorldId.value,
      lorebookPolicy: lorebookPolicy.value, hasExcludedDefaultLore,
      bookBindings: buildCanonicalBookBindings(effectiveBookIds, allLorebooks.value, worldLorebooks.value),
      adventureBinding: adventureBindingPayload.value, moduleWorldApplies: moduleWorldApplies.value, moduleWorldId: moduleWorldId.value,
      adventureName: selectedAdventure.value?.name, adventureSummary: selectedAdventure.value?.summary,
      recommendedWorldInstalled: recommendedWorldInstalled.value, recommendedWorldId: recommendedWorldId.value,
      gameLanguage: gameLanguage.value, difficulty: difficulty.value, narrativePerspective: narrativePerspective.value, storyMode: storyMode.value,
      supportsAdvancement: supportsAdvancement.value, advancementMode: advancementMode.value, advancementAuthority: advancementAuthority.value,
      gmStyleFollowWorld: gmStyleFollowWorld.value, gmTone: gmTone.value, gmVerbosity: gmVerbosity.value, gmPace: gmPace.value, gmCustomInstructions: gmCustomInstructions.value,
      openRoom: openRoom.value, roomPassword: roomPassword.value, mapBackground: selectedMapBackground, players: playersPayload,
    })
    const res = await gamesApi.create(payload)
    if (res.ok === false || res.error) throw new Error(res.error || t('requestFailed'))
    if (res.game_key && coverBase64.value) {
      await gamesApi.setSceneImage(res.game_key, { file_data: coverBase64.value, file_name: coverFileName.value || 'cover.jpg' }).catch(() => null)
    }
    await finishGameLaunch(String(res.game_key || ''), res.generated_password)
  } catch (err) { toast.error(errorMessage(err)) } finally { creating.value = false }
}

function goNextStep() {
  if (step.value === 1 && !canAdvanceStep1.value) {
    toast.error(launchMode.value === 'adventure' && adventureIssue.value ? t(adventureIssue.value) : t('createStep1Required'))
    return
  }
  if (step.value < 3) step.value = (step.value + 1) as 1 | 2 | 3
}

function applyGameDefaultsFromSettings() {
  applyGameDefaultsConfig(settingsStore.config.game_defaults as Record<string, unknown> | undefined, {
    narrativePerspective, storyMode, gmStyleFollowWorld, gmTone, gmVerbosity, gmPace, gmCustomInstructions, advancementMode, advancementAuthority,
  })
}

function restoreDraft() {
  hasSavedDraft.value = restoreCreateWizardDraftToRefs({
    launchMode, selectedWorldId, adventureWorldId, templateWorldName, templateWorldDesc, customWorldName, customWorldDesc,
    generatedWorldId, adventureWorldName, adventureWorldDesc, selectedRuleId, lorebookPolicy, selectedLorebookIds,
    gameLanguage, difficulty, narrativePerspective, storyMode, gmStyleFollowWorld, gmTone, gmVerbosity, gmPace,
    gmCustomInstructions, soloMode, openRoom, mapBackgroundChoice, party, advancementMode, advancementAuthority,
    restoreAdventureKey: key => adventureSelection.restoreSelection(key),
    syncPartyControls,
  })
}

async function loadOptions() {
  loading.value = true
  loadError.value = ''
  try {
    const [r, w, c] = await Promise.allSettled([catalogApi.rules(gameLanguage.value), catalogApi.worlds(gameLanguage.value), charactersApi.listCards(), settingsStore.load().catch(() => null)])
    if (r.status === 'fulfilled') { rules.value = r.value.rules || []; if (!selectedRuleId.value && rules.value.length) selectedRuleId.value = rules.value[0]!.rule_id }
    if (w.status === 'fulfilled') worlds.value = w.value.templates || w.value.worlds || []
    if (c.status === 'fulfilled') cards.value = c.value.cards || []
    if (r.status === 'rejected' && w.status === 'rejected' && !rules.value.length && !worlds.value.length) {
      loadError.value = errorMessage(r.reason)
      return
    }
    if (!hasSavedDraft.value) applyGameDefaultsFromSettings()

    const qSeed = String(route.query.seed || '')
    const qWorld = String(route.query.world || route.query.world_id || '')
    const launchTarget = launchTargetFromQuery(route.query as Record<string, unknown>)
    if (qSeed) { step.value = 1; launchMode.value = 'seed'; seedCode.value = qSeed }
    else if (launchTarget) {
      step.value = 1
      launchMode.value = 'adventure'
      adventureWorldId.value = ''
      await adventureSelection.initializeLaunch(launchTarget, rules.value)
      if (selectedAdventure.value) {
        adventureWorldName.value = String(selectedAdventure.value.title || selectedAdventure.value.name || selectedAdventure.value.adventure_id)
        adventureWorldDesc.value = String(selectedAdventure.value.opening_prompt || selectedAdventure.value.summary || selectedAdventure.value.description || '')
      }
      lorebookPolicy.value = activeWorldId.value ? 'world_default' : 'blank'
    } else if (qWorld) {
      step.value = 1
      const matched = worlds.value.find(item => worldIdOf(item) === qWorld)
      if (matched) { launchMode.value = 'template'; selectWorldTemplate(matched) }
    } else if (launchMode.value === 'template' && !selectedWorldId.value && worlds.value.length) {
      selectWorldTemplate(worlds.value[0]!)
    }
    await Promise.allSettled([loadWorldLorebooks(activeWorldId.value), loadAllLorebooks()])
    catalogueReady.value = true
  } finally { loading.value = false }
}

watch(activeWorldId, (id) => { excludedDefaultLorebookIds.value = []; void loadWorldLorebooks(id) })
watch(lorebookPolicy, (pol) => { if (pol === 'custom' && !allLorebooks.value.length) void loadAllLorebooks() })
watch(selectedRuleId, (ruleId) => {
  const linked = galLinkageForActiveRule(ruleId, { playMode: launchMode.value === 'adventure' ? 'adventure' : (isGalRule.value ? 'gal' : 'free'), solo: soloMode.value })
  if (linked) soloMode.value = linked.solo
  if (ruleId === GAL_RULE_ID) soloMode.value = true
}, { immediate: true })
watch([selectedRuleId, gameLanguage], () => { void syncRuleBuilder() }, { immediate: true })
watch(gameLanguage, async (lang, prev) => {
  if (!catalogueReady.value || lang === prev) return
  try {
    const [wRes, rRes] = await Promise.all([catalogApi.worlds(lang), catalogApi.rules(lang)])
    worlds.value = wRes.templates || wRes.worlds || []
    rules.value = rRes.rules || []
  } catch { /* keep last usable catalog */ }
})
watch(
  [step, launchMode, selectedWorldId, adventureWorldId, templateWorldName, templateWorldDesc, customWorldName, customWorldDesc, generatedWorldId, adventureSelectedKey, adventureWorldName, adventureWorldDesc, selectedRuleId, lorebookPolicy, selectedLorebookIds, gameLanguage, difficulty, narrativePerspective, storyMode, gmStyleFollowWorld, gmTone, gmVerbosity, gmPace, gmCustomInstructions, soloMode, openRoom, mapBackgroundChoice, party],
  () => scheduleDraftSave({
    step: step.value, launchMode: launchMode.value, selectedWorldId: selectedWorldId.value, adventureWorldId: adventureWorldId.value, templateWorldName: templateWorldName.value, templateWorldDesc: templateWorldDesc.value,
    customWorldName: customWorldName.value, customWorldDesc: customWorldDesc.value, generatedWorldId: generatedWorldId.value, adventureSelectedKey: adventureSelectedKey.value,
    adventureWorldName: adventureWorldName.value, adventureWorldDesc: adventureWorldDesc.value, selectedRuleId: selectedRuleId.value, lorebookPolicy: lorebookPolicy.value,
    selectedLorebookIds: selectedLorebookIds.value, gameLanguage: gameLanguage.value, difficulty: difficulty.value, narrativePerspective: narrativePerspective.value,
    storyMode: storyMode.value, gmStyleFollowWorld: gmStyleFollowWorld.value, gmTone: gmTone.value, gmVerbosity: gmVerbosity.value, gmPace: gmPace.value,
    gmCustomInstructions: gmCustomInstructions.value, soloMode: soloMode.value, openRoom: openRoom.value, mapBackgroundChoice: mapBackgroundChoice.value, party: party.value,
  }),
  { deep: true },
)

onMounted(() => { restoreDraft(); void loadOptions() })
onBeforeUnmount(() => { revokeCoverPreview() })
</script>

<template>
  <DfPageShell eyebrow="NEW CAMPAIGN" :title="t('createNewGame')" :subtitle="t('createGameSubtitle')">
    <template #leading>
      <DfButton size="icon" variant="outline" @click="navigateBack"><ArrowLeft class="h-4 w-4" /></DfButton>
    </template>

    <div v-if="settingsStore.loaded && !aiConfigured" class="rounded-2xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
      <span class="inline-flex items-center gap-2 text-[var(--warning)] font-medium"><AlertTriangle class="h-4 w-4 shrink-0" /><span>{{ t('quickAiSetupSubtitle') }}</span></span>
      <DfButton size="xs" variant="primary" @click="router.push('/settings')">{{ t('quickAiSetup') }}</DfButton>
    </div>

    <DfLoadingState :loading="loading" :loaded="catalogueReady" :error="loadError" variant="split" @retry="loadOptions">
      <QuickStarterCards v-if="showStarterSection && settingsStore.loaded && aiConfigured && worlds.length && rules.length" :worlds="worlds" :rules="rules" show-custom-link @open-custom="starterOpen = false; hasSavedDraft = true" />
      <div v-else-if="settingsStore.loaded && aiConfigured && worlds.length && rules.length" class="flex justify-end">
        <DfButton size="xs" variant="ghost" @click="starterOpen = true"><Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" /><span>{{ t('quickStarterShowBtn') }}</span></DfButton>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-[248px_minmax(0,1fr)] gap-5 items-start">
        <CreateWizardRail
          :step="step" :launch-mode="launchMode" :seed-code="seedCode"
          :active-world-name="activeWorldName" :active-rule-display-name="activeRuleDisplayName" :lore-summary-label="loreSummaryLabel"
          :solo-mode="soloMode" :party-count="party.length" :creating="creating || creatingFromSeed" :can-launch="canAdvanceStep1"
          @select-step="$event === 1 || canAdvanceStep1 ? (step = $event) : goNextStep()" @launch="createGame"
        />

        <section class="df-glass-panel rounded-2xl p-5 md:p-6 space-y-6">
          <CreateStep1World
            v-if="step === 1"
            :launch-mode="launchMode" :seed-code="seedCode" :creating-from-seed="creatingFromSeed"
            :worlds="worlds" :selected-world-id="activeWorldId" :has-world-default-lore="hasWorldDefaultLore"
            :rules="rules" :selected-rule-id="selectedRuleId" :displayed-lorebooks="displayedLorebooks"
            :selected-lorebook-ids="selectedLorebookIds" :excluded-default-lorebook-ids="excludedDefaultLorebookIds"
            :lorebook-policy="lorebookPolicy" :active-world-name="activeWorldName" :active-world-desc="activeWorldDesc"
            :ai-seed="aiSeed" :crafting-world="craftingWorld" :crafting-rule="craftingRule" :generated-world-preview="generatedWorldPreview"
            :adventure-catalogue="adventureCatalogue" :adventure-selected-key="adventureSelectedKey"
            :selected-adventure="selectedAdventure" :adventure-issue="adventureIssue" :adventure-loading="adventureLoading"
            @switch-mode="switchLaunchMode"
            @update:seed-code="seedCode = $event"
            @create-from-seed="createFromSeed"
            @select-world="selectWorldTemplate"
            @update:ai-seed="aiSeed = $event"
            @ai-craft-world="aiCraftWorld"
            @ai-craft-rule="aiCraftRule"
            @select-adventure="handleSelectAdventure"
            @select-rule="selectedRuleId = $event"
            @apply-recommended-world="adventureWorldId = $event; lorebookPolicy = $event ? 'world_default' : 'blank'"
            @update:active-world-name="activeWorldName = $event"
            @update:active-world-desc="activeWorldDesc = $event"
            @update:lorebook-policy="lorebookPolicy = $event"
            @toggle-lorebook="toggleLorebook"
            @exclude-default-lorebook="excludeDefaultLorebook"
            @restore-default-lorebooks="excludedDefaultLorebookIds = []"
          />

          <CreatePartyStep
            v-else-if="step === 2"
            ref="partyStepRef"
            :party="party" :cards="cards" :rule-builder="ruleBuilder" :solo-mode="soloMode" :open-room="openRoom"
            :room-password="roomPassword" :is-gal-rule="isGalRule" :active-rule-id="selectedRuleId"
            :game-language="gameLanguage" :import-embedded-lore="importEmbeddedLore"
            :ai-providers="settingsStore.config.ai_providers || []"
            @update:solo-mode="soloMode = $event" @update:open-room="openRoom = $event"
            @update:room-password="roomPassword = $event" @update:import-embedded-lore="importEmbeddedLore = $event"
            @add-seat="addSeat" @remove-seat="removeSeat" @cycle-control="cycleSeatControl"
            @apply-card="applyCardToSeat" @update-seat="updateSeat" @refresh-cards="refreshCardsList"
            @review-seat="openReviewForSeat($event, false)" @import-st="handleImportStCard"
          />

          <CreatePrefsStep
            v-else
            :game-language="gameLanguage" :difficulty="difficulty" :narrative-perspective="narrativePerspective" :story-mode="storyMode"
            :supports-advancement="supportsAdvancement" :advancement-mode="advancementMode" :advancement-authority="advancementAuthority"
            :gm-style-follow-world="gmStyleFollowWorld" :gm-tone="gmTone" :gm-verbosity="gmVerbosity" :gm-pace="gmPace"
            :gm-custom-instructions="gmCustomInstructions" :cover-file-name="coverFileName" :cover-preview="coverPreview"
            :map-background-choice="mapBackgroundChoice" :map-background-file-name="mapBackgroundFileName" :is-seed-mode="launchMode === 'seed'"
            :bind-qq-group="bindQqGroup" :bot-adapter-installed="botAdapterInstalled" :bot-adapter-ready="botAdapterReady" :bot-adapter-name="botAdapterName"
            @update:bind-qq-group="bindQqGroup = $event"
            @update:game-language="gameLanguage = $event" @update:difficulty="difficulty = $event"
            @update:narrative-perspective="narrativePerspective = $event" @update:story-mode="storyMode = $event"
            @update:advancement-mode="advancementMode = $event" @update:advancement-authority="advancementAuthority = $event"
            @update:gm-style-follow-world="gmStyleFollowWorld = $event" @update:gm-tone="gmTone = $event"
            @update:gm-verbosity="gmVerbosity = $event" @update:gm-pace="gmPace = $event"
            @update:gm-custom-instructions="gmCustomInstructions = $event" @update:map-background-choice="mapBackgroundChoice = $event"
            @pick-cover="handleCoverPick" @pick-map-background="handleMapBackgroundPick"
            @clear-map-background="mapBackgroundFile = null; mapBackgroundFileName = ''"
          />

          <footer class="flex items-center justify-between pt-4 border-t border-[var(--border-subtle)]">
            <DfButton v-if="step > 1" variant="outline" @click="step = (step - 1) as 1 | 2 | 3"><ArrowLeft class="h-4 w-4" /><span>{{ t('previous') }}</span></DfButton>
            <DfButton v-else variant="ghost" @click="navigateBack">{{ t('cancel') }}</DfButton>
            <div class="flex items-center gap-2">
              <DfButton v-if="step < 3" variant="primary" :disabled="step === 1 && !canAdvanceStep1" @click="goNextStep"><span>{{ t('next') }}</span><ArrowRight class="h-4 w-4" /></DfButton>
              <DfButton v-else variant="primary" size="lg" :loading="creating || creatingFromSeed" :disabled="!canAdvanceStep1" @click="createGame"><Sparkles class="h-4 w-4" /><span>{{ t('startAdventure') }}</span></DfButton>
            </div>
          </footer>
        </section>
      </div>
    </DfLoadingState>

    <CreateLaunchSuccessModal :open="launchSuccessModal.open" :password="launchSuccessModal.password" :game-key="launchSuccessModal.gameKey" :bind-qq-group="bindQqGroup" @confirm="confirmLaunchSuccessModal" />
    <CreateCardReviewModal
      :open="reviewModal.open"
      :character-name="reviewSeat?.character_name || ''"
      :source-rule-name="reviewModal.sourceRuleName"
      :target-rule-name="activeRuleDisplayName"
      :presets="ruleBuilder.quickPresets"
      :initial-preset-id="reviewSeat?.preset_id"
      :require-authoritative="requiresAuthoritativeRule"
      @convert="onReviewConvert"
      @keep="onReviewKeep"
      @open-builder="onReviewOpenBuilder"
      @cancel="reviewModal.open = false"
    />
  </DfPageShell>
</template>
