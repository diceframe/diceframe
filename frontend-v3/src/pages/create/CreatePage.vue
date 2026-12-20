<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertTriangle, ArrowLeft, ArrowRight, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import CreateCardReviewModal from './CreateCardReviewModal.vue'
import type { LorebookPolicy } from './CreateCatalogPickers.vue'
import CreateGeneratedPasswordModal from './CreateGeneratedPasswordModal.vue'
import CreatePartyStep, { type PartyDraft } from './CreatePartyStep.vue'
import CreatePrefsStep from './CreatePrefsStep.vue'
import CreateStep1World, { type GeneratedWorldPreview, type LaunchMode } from './CreateStep1World.vue'
import CreateWizardRail from './CreateWizardRail.vue'
import { errorMessage } from '@/api/client'
import { catalogApi, charactersApi, gamesApi, generationApi, lorebookApi } from '@/api/endpoints'
import { mapBackgroundSelection, uploadMapBackground, validateMapBackgroundFile } from '@/api/mapBackgrounds'
import { fileToBase64 } from '@/api/sceneImages'
import type { CharacterCard, LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { launchTargetFromQuery, useAdventureSelection } from '@/features/create/adventureSelection'
import { cardControlAt, cycleCardControl, defaultCardControl, removeCardControl, syncCardControls } from '@/features/create/cardControl'
import { buildCanonicalBookBindings, buildCreateGamePayload, buildSeatPlayerPayload, canonicalHasCompatibleRule, cardHasCompatibleAuth, clearCreateWizardDraft, extractGeneratedWorldResult, hydrateSeatFromCard, loadCreateWizardDraft, saveCreateWizardDraft } from '@/features/create/createDraftStorage'
import { GAL_RULE_ID, galCreateIsConsistent, galLinkageForActiveRule } from '@/features/create/galMode'
import { roomPasswordProblem, roomPasswordProblemMessage } from '@/features/create/roomPassword'
import { discoverRuleBuilder, finalizeAuthoritativeCharacter, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleTitle } from '@/lib/ruleDisplay'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const gamesStore = useGamesStore()
const settingsStore = useSettingsStore()
const toast = useToastStore()

const step = ref<1 | 2 | 3>(1)
const launchMode = ref<LaunchMode>('template')
const rules = ref<RuleSummary[]>([])
const worlds = ref<WorldSummary[]>([])
const worldLorebooks = ref<LorebookCard[]>([])
const allLorebooks = ref<LorebookCard[]>([])
const cards = ref<CharacterCard[]>([])

const loading = ref(false)
const catalogueReady = ref(false)
const hasSavedDraft = ref(false)
const creating = ref(false)
const craftingWorld = ref(false)
const craftingRule = ref(false)

const selectedWorldId = ref('')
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

const gameLanguage = ref<string>(locale.value)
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

const generatedPasswordModal = ref({ open: false, password: '', gameKey: '' })
const reviewModal = ref({ open: false, seatIndex: -1, sourceRuleName: '', pendingCreate: false })

const isGalRule = computed(() => selectedRuleId.value === GAL_RULE_ID)
const selectedRule = computed(() => rules.value.find(r => r.rule_id === selectedRuleId.value) || null)
const supportsAdventurePackages = computed(() => {
  const formats = (selectedRule.value?.ruleset_runtime?.capabilities as Record<string, unknown> | undefined)?.adventure_formats
  return Array.isArray(formats) && formats.length > 0
})
const supportsAdvancement = computed(() => {
  const caps = selectedRule.value?.ruleset_runtime?.capabilities
  return Boolean(caps?.advancement || caps?.level_up || caps?.character_advancement)
})
const adventureActive = computed(() => launchMode.value === 'adventure')

const adventureSelection = useAdventureSelection({
  rule: selectedRuleId,
  world: selectedWorldId,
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

const aiConfigured = computed(() => settingsStore.hasConfiguredProvider)
const displayedLorebooks = computed(() => (launchMode.value === 'template' && lorebookPolicy.value === 'world_default' ? worldLorebooks.value : (allLorebooks.value.length ? allLorebooks.value : worldLorebooks.value)))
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

async function syncRuleBuilder() {
  if (!selectedRuleId.value) { ruleBuilder.value = { supported: false, quickPresets: [], genericChoices: null }; return }
  ruleBuilder.value = await discoverRuleBuilder(selectedRuleId.value, gameLanguage.value)
  const validPresetIds = new Set(ruleBuilder.value.quickPresets.map(p => p.id))
  for (const seat of party.value) {
    if (seat.preset_id && !validPresetIds.has(seat.preset_id)) seat.preset_id = undefined
    if (seat.card_id) seat.conversionDecision = undefined
  }
}

async function loadWorldLorebooks(worldId: string) {
  if (!worldId) { worldLorebooks.value = []; return }
  try { const res = await lorebookApi.books(worldId, false); worldLorebooks.value = res.books || res.lorebooks || [] } catch { worldLorebooks.value = [] }
}

async function loadAllLorebooks() {
  try { const res = await lorebookApi.books(undefined, true); allLorebooks.value = res.books || res.lorebooks || [] } catch { allLorebooks.value = [] }
}

function switchLaunchMode(next: LaunchMode) {
  launchMode.value = next
  if (next === 'seed') { step.value = 1; return }
  if (next === 'template') {
    lorebookPolicy.value = selectedWorldId.value ? 'world_default' : 'blank'
    if (selectedWorldId.value) void loadWorldLorebooks(selectedWorldId.value)
  } else {
    if (lorebookPolicy.value === 'world_default') lorebookPolicy.value = 'blank'
    if (!allLorebooks.value.length) void loadAllLorebooks()
  }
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
  await adventureSelection.selectAdventure(key, rules.value)
  const adv = selectedAdventure.value
  if (adv) {
    adventureWorldName.value = String(adv.title || adv.name || adv.adventure_id)
    adventureWorldDesc.value = String(adv.opening_prompt || adv.summary || adv.description || '')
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
  party.value.push({ id: `seat-${Date.now().toString(36)}`, character_name: '', race: '', class: '', background: '', control: defaultCardControl(party.value.length) })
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

async function handleImportStCard(file: File) {
  try {
    const res = await charactersApi.importCards({
      file_name: file.name,
      file_data: await fileToBase64(file),
      target: 'character_card',
      include_character_book: importEmbeddedLore.value,
      ...(launchMode.value === 'template' && selectedWorldId.value ? { world_id: selectedWorldId.value } : {}),
    })
    cards.value = (await charactersApi.listCards()).cards || []
    const first = res.cards?.[0]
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
    if (p.card_id && !hasAuth && disc.supported && !p.conversionDecision) {
      const partyIdx = party.value.findIndex(item => item.id === p.id)
      if (partyIdx >= 0) { step.value = 2; openReviewForSeat(partyIdx, true); return null }
    }
    const shouldFinalize = disc.supported && Boolean(p.preset_id) && !canonicalHasCompatibleRule(p.ruleset_character, selectedRuleId.value) && (!p.card_id || p.conversionDecision === 'preset')
    if (shouldFinalize && p.preset_id) {
      const finalized = await finalizeAuthoritativeCharacter(selectedRuleId.value, disc, { presetId: p.preset_id, name: charName, background: p.background.trim(), language: gameLanguage.value })
      if (finalized) { out.push({ ...finalized, character_name: charName, ...(p.portrait ? { portrait: p.portrait } : {}), control }); continue }
    }
    out.push(buildSeatPlayerPayload(p, matchedCard, selectedRuleId.value, control, charName))
  }
  return out
}

async function finishGameLaunch(gameKey: string, generatedPassword?: string) {
  clearCreateWizardDraft()
  await gamesStore.load()
  toast.success(t('gameCreated'))
  if (gameKey) gamesStore.selectGame(gameKey)
  if (generatedPassword) { generatedPasswordModal.value = { open: true, password: generatedPassword, gameKey }; return }
  void router.push(gameKey ? { name: 'play', query: { game: gameKey } } : '/overview')
}

function confirmGeneratedPasswordModal() {
  const gk = generatedPasswordModal.value.gameKey
  generatedPasswordModal.value = { open: false, password: '', gameKey: '' }
  void router.push(gk ? { name: 'play', query: { game: gk } } : '/overview')
}

async function createFromSeed() {
  if (!seedCode.value.trim()) return
  creatingFromSeed.value = true
  try {
    const disc = selectedRuleId.value ? await discoverRuleBuilder(selectedRuleId.value, gameLanguage.value) : ruleBuilder.value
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
    const disc = await discoverRuleBuilder(selectedRuleId.value, gameLanguage.value)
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
      selectedRuleId: selectedRuleId.value, selectedWorldId: selectedWorldId.value, generatedWorldId: generatedWorldId.value,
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
  const d = settingsStore.config.game_defaults
  if (!d || typeof d !== 'object') return
  if (d.narrative_perspective === 'auto' || d.narrative_perspective === 'immersive' || d.narrative_perspective === 'third_person') narrativePerspective.value = d.narrative_perspective
  if (d.story_mode === 'prose' || d.story_mode === 'dialogue') storyMode.value = d.story_mode
  if (d.gm_style_override && typeof d.gm_style_override === 'object') {
    const ov = d.gm_style_override as Record<string, unknown>
    gmStyleFollowWorld.value = false
    if (typeof ov.tone === 'string') gmTone.value = ov.tone
    if (typeof ov.verbosity === 'string' && ov.verbosity) gmVerbosity.value = ov.verbosity
    if (typeof ov.pace === 'string' && ov.pace) gmPace.value = ov.pace
    if (typeof ov.custom_instructions === 'string') gmCustomInstructions.value = ov.custom_instructions
  } else if (d.gm_style_override === null) {
    gmStyleFollowWorld.value = true
  }
  if (d.advancement_mode === 'milestone' || d.advancement_mode === 'xp') advancementMode.value = d.advancement_mode
  if (d.advancement_authority === 'ai_gm' || d.advancement_authority === 'gm') advancementAuthority.value = d.advancement_authority
}

function restoreDraft() {
  const d = loadCreateWizardDraft()
  if (!d) return
  hasSavedDraft.value = true
  if (d.launchMode) launchMode.value = d.launchMode
  if (typeof d.selectedWorldId === 'string') selectedWorldId.value = d.selectedWorldId
  if (typeof d.templateWorldName === 'string') templateWorldName.value = d.templateWorldName
  if (typeof d.templateWorldDesc === 'string') templateWorldDesc.value = d.templateWorldDesc
  if (typeof d.customWorldName === 'string') customWorldName.value = d.customWorldName
  if (typeof d.customWorldDesc === 'string') customWorldDesc.value = d.customWorldDesc
  if (typeof d.generatedWorldId === 'string') generatedWorldId.value = d.generatedWorldId
  if (typeof d.adventureSelectedKey === 'string' && d.adventureSelectedKey) adventureSelection.restoreSelection(d.adventureSelectedKey)
  if (typeof d.adventureWorldName === 'string') adventureWorldName.value = d.adventureWorldName
  if (typeof d.adventureWorldDesc === 'string') adventureWorldDesc.value = d.adventureWorldDesc
  if (typeof d.selectedRuleId === 'string' && d.selectedRuleId) selectedRuleId.value = d.selectedRuleId
  if (d.lorebookPolicy) lorebookPolicy.value = d.lorebookPolicy
  if (Array.isArray(d.selectedLorebookIds)) selectedLorebookIds.value = d.selectedLorebookIds.map(String)
  if (typeof d.gameLanguage === 'string' && d.gameLanguage) gameLanguage.value = d.gameLanguage
  if (d.difficulty) difficulty.value = d.difficulty
  if (d.narrativePerspective) narrativePerspective.value = d.narrativePerspective
  if (d.storyMode) storyMode.value = d.storyMode
  if (typeof d.gmStyleFollowWorld === 'boolean') gmStyleFollowWorld.value = d.gmStyleFollowWorld
  if (typeof d.gmTone === 'string') gmTone.value = d.gmTone
  if (typeof d.gmVerbosity === 'string' && d.gmVerbosity) gmVerbosity.value = d.gmVerbosity
  if (typeof d.gmPace === 'string' && d.gmPace) gmPace.value = d.gmPace
  if (typeof d.gmCustomInstructions === 'string') gmCustomInstructions.value = d.gmCustomInstructions
  if (typeof d.soloMode === 'boolean') soloMode.value = d.soloMode
  if (typeof d.openRoom === 'boolean') openRoom.value = d.openRoom
  if (typeof d.mapBackgroundChoice === 'string' && d.mapBackgroundChoice) mapBackgroundChoice.value = d.mapBackgroundChoice
  if (Array.isArray(d.party) && d.party.length) { party.value = d.party; syncPartyControls() }
}

async function loadOptions() {
  loading.value = true
  try {
    const [r, w, c] = await Promise.allSettled([catalogApi.rules(gameLanguage.value), catalogApi.worlds(gameLanguage.value), charactersApi.listCards(), settingsStore.load().catch(() => null)])
    if (r.status === 'fulfilled') { rules.value = r.value.rules || []; if (!selectedRuleId.value && rules.value.length) selectedRuleId.value = rules.value[0]!.rule_id }
    if (w.status === 'fulfilled') worlds.value = w.value.templates || w.value.worlds || []
    if (c.status === 'fulfilled') cards.value = c.value.cards || []
    if (!hasSavedDraft.value) applyGameDefaultsFromSettings()

    const qSeed = String(route.query.seed || '')
    const qWorld = String(route.query.world || route.query.world_id || '')
    const launchTarget = launchTargetFromQuery(route.query as Record<string, unknown>)
    if (qSeed) { step.value = 1; launchMode.value = 'seed'; seedCode.value = qSeed }
    else if (launchTarget) {
      step.value = 1
      launchMode.value = 'adventure'
      lorebookPolicy.value = 'blank'
      await adventureSelection.initializeLaunch(launchTarget, rules.value)
      if (selectedAdventure.value) {
        adventureWorldName.value = String(selectedAdventure.value.title || selectedAdventure.value.name || selectedAdventure.value.adventure_id)
        adventureWorldDesc.value = String(selectedAdventure.value.opening_prompt || selectedAdventure.value.summary || selectedAdventure.value.description || '')
      }
    } else if (qWorld) {
      step.value = 1
      const matched = worlds.value.find(item => worldIdOf(item) === qWorld)
      if (matched) { launchMode.value = 'template'; selectWorldTemplate(matched) }
    } else if (launchMode.value === 'template' && !selectedWorldId.value && worlds.value.length) {
      selectWorldTemplate(worlds.value[0]!)
    }
    await Promise.allSettled([loadWorldLorebooks(selectedWorldId.value), loadAllLorebooks()])
    catalogueReady.value = true
  } finally { loading.value = false }
}

watch(selectedWorldId, (id) => { excludedDefaultLorebookIds.value = []; void loadWorldLorebooks(id) })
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
  [step, launchMode, selectedWorldId, templateWorldName, templateWorldDesc, customWorldName, customWorldDesc, generatedWorldId, adventureSelectedKey, adventureWorldName, adventureWorldDesc, selectedRuleId, lorebookPolicy, selectedLorebookIds, gameLanguage, difficulty, narrativePerspective, storyMode, gmStyleFollowWorld, gmTone, gmVerbosity, gmPace, gmCustomInstructions, soloMode, openRoom, mapBackgroundChoice, party],
  () => saveCreateWizardDraft({
    step: step.value, launchMode: launchMode.value, selectedWorldId: selectedWorldId.value, templateWorldName: templateWorldName.value, templateWorldDesc: templateWorldDesc.value,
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

    <div v-if="!aiConfigured" class="rounded-2xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
      <span class="inline-flex items-center gap-2 text-[var(--warning)] font-medium"><AlertTriangle class="h-4 w-4 shrink-0" /><span>{{ t('quickAiSetupSubtitle') }}</span></span>
      <DfButton size="xs" variant="primary" @click="router.push('/settings')">{{ t('quickAiSetup') }}</DfButton>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-[248px_minmax(0,1fr)] gap-5 items-start">
      <CreateWizardRail
        :step="step"
        :launch-mode="launchMode"
        :seed-code="seedCode"
        :active-world-name="activeWorldName"
        :active-rule-display-name="activeRuleDisplayName"
        :lore-summary-label="loreSummaryLabel"
        :solo-mode="soloMode"
        :party-count="party.length"
        :creating="creating || creatingFromSeed"
        :can-launch="canAdvanceStep1"
        @select-step="$event === 1 || canAdvanceStep1 ? (step = $event) : goNextStep()"
        @launch="createGame"
      />

      <section class="df-glass-panel rounded-2xl p-5 md:p-6 space-y-6">
        <CreateStep1World
          v-if="step === 1"
          :launch-mode="launchMode"
          :seed-code="seedCode"
          :creating-from-seed="creatingFromSeed"
          :worlds="worlds"
          :selected-world-id="selectedWorldId"
          :rules="rules"
          :selected-rule-id="selectedRuleId"
          :displayed-lorebooks="displayedLorebooks"
          :selected-lorebook-ids="selectedLorebookIds"
          :excluded-default-lorebook-ids="excludedDefaultLorebookIds"
          :lorebook-policy="lorebookPolicy"
          :active-world-name="activeWorldName"
          :active-world-desc="activeWorldDesc"
          :ai-seed="aiSeed"
          :crafting-world="craftingWorld"
          :crafting-rule="craftingRule"
          :generated-world-preview="generatedWorldPreview"
          :adventure-catalogue="adventureCatalogue"
          :adventure-selected-key="adventureSelectedKey"
          :selected-adventure="selectedAdventure"
          :adventure-issue="adventureIssue"
          :adventure-loading="adventureLoading"
          @switch-mode="switchLaunchMode"
          @update:seed-code="seedCode = $event"
          @create-from-seed="createFromSeed"
          @select-world="selectWorldTemplate"
          @update:ai-seed="aiSeed = $event"
          @ai-craft-world="aiCraftWorld"
          @ai-craft-rule="aiCraftRule"
          @select-adventure="handleSelectAdventure"
          @select-rule="selectedRuleId = $event"
          @apply-recommended-world="selectedWorldId = $event"
          @update:active-world-name="activeWorldName = $event"
          @update:active-world-desc="activeWorldDesc = $event"
          @update:lorebook-policy="lorebookPolicy = $event"
          @toggle-lorebook="toggleLorebook"
          @exclude-default-lorebook="excludeDefaultLorebook"
          @restore-default-lorebooks="excludedDefaultLorebookIds = []"
        />

        <CreatePartyStep
          v-else-if="step === 2"
          :party="party"
          :cards="cards"
          :rule-builder="ruleBuilder"
          :solo-mode="soloMode"
          :open-room="openRoom"
          :room-password="roomPassword"
          :is-gal-rule="isGalRule"
          :active-rule-id="selectedRuleId"
          :game-language="gameLanguage"
          :import-embedded-lore="importEmbeddedLore"
          @update:solo-mode="soloMode = $event"
          @update:open-room="openRoom = $event"
          @update:room-password="roomPassword = $event"
          @update:import-embedded-lore="importEmbeddedLore = $event"
          @add-seat="addSeat"
          @remove-seat="removeSeat"
          @cycle-control="cycleSeatControl"
          @apply-card="applyCardToSeat"
          @update-seat="updateSeat"
          @refresh-cards="refreshCardsList"
          @review-seat="openReviewForSeat($event, false)"
          @import-st="handleImportStCard"
        />

        <CreatePrefsStep
          v-else
          :game-language="gameLanguage"
          :difficulty="difficulty"
          :narrative-perspective="narrativePerspective"
          :story-mode="storyMode"
          :supports-advancement="supportsAdvancement"
          :advancement-mode="advancementMode"
          :advancement-authority="advancementAuthority"
          :gm-style-follow-world="gmStyleFollowWorld"
          :gm-tone="gmTone"
          :gm-verbosity="gmVerbosity"
          :gm-pace="gmPace"
          :gm-custom-instructions="gmCustomInstructions"
          :cover-file-name="coverFileName"
          :cover-preview="coverPreview"
          :map-background-choice="mapBackgroundChoice"
          :map-background-file-name="mapBackgroundFileName"
          :is-seed-mode="launchMode === 'seed'"
          @update:game-language="gameLanguage = $event"
          @update:difficulty="difficulty = $event"
          @update:narrative-perspective="narrativePerspective = $event"
          @update:story-mode="storyMode = $event"
          @update:advancement-mode="advancementMode = $event"
          @update:advancement-authority="advancementAuthority = $event"
          @update:gm-style-follow-world="gmStyleFollowWorld = $event"
          @update:gm-tone="gmTone = $event"
          @update:gm-verbosity="gmVerbosity = $event"
          @update:gm-pace="gmPace = $event"
          @update:gm-custom-instructions="gmCustomInstructions = $event"
          @update:map-background-choice="mapBackgroundChoice = $event"
          @pick-cover="handleCoverPick"
          @pick-map-background="handleMapBackgroundPick"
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

    <CreateGeneratedPasswordModal :open="generatedPasswordModal.open" :password="generatedPasswordModal.password" @confirm="confirmGeneratedPasswordModal" />
    <CreateCardReviewModal
      :open="reviewModal.open"
      :character-name="reviewSeat?.character_name || ''"
      :source-rule-name="reviewModal.sourceRuleName"
      :target-rule-name="activeRuleDisplayName"
      :presets="ruleBuilder.quickPresets"
      :initial-preset-id="reviewSeat?.preset_id"
      @convert="onReviewConvert"
      @keep="onReviewKeep"
      @cancel="reviewModal.open = false"
    />
  </DfPageShell>
</template>
