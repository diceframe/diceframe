<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronDown,
  ChevronUp,
  Compass,
  KeyRound,
  ScrollText,
  Sparkles,
  Wand2,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSectionLink from '@/components/ui/DfSectionLink.vue'
import CreateCatalogPickers, { type LorebookPolicy } from './CreateCatalogPickers.vue'
import CreatePartyStep, { type PartyDraft } from './CreatePartyStep.vue'
import CreatePrefsStep from './CreatePrefsStep.vue'
import { catalogApi, charactersApi, gamesApi, generationApi, lorebookApi } from '@/api/endpoints'
import { discoverRuleBuilder, finalizeAuthoritativeCharacter, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { errorMessage } from '@/api/client'
import { fileToBase64 } from '@/api/sceneImages'
import type { CharacterCard, LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleTitle } from '@/lib/ruleDisplay'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

type LaunchMode = 'template' | 'custom' | 'adventure' | 'seed'

const DRAFT_KEY = 'df_v3_create_wizard_draft_v2'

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
const adventures = ref<Array<Record<string, unknown>>>([])
const worldLorebooks = ref<LorebookCard[]>([])
const allLorebooks = ref<LorebookCard[]>([])
const cards = ref<CharacterCard[]>([])

const loading = ref(false)
const creating = ref(false)
const craftingWorld = ref(false)
const craftingRule = ref(false)
const aiAssistOpen = ref(false)

// Separated world text buffers so switching between Template & Custom never leaks stale fields
const selectedWorldId = ref('')
const templateWorldName = ref('')
const templateWorldDesc = ref('')
const customWorldName = ref('')
const customWorldDesc = ref('')
const selectedAdventureId = ref('')
const adventureWorldName = ref('')
const adventureWorldDesc = ref('')

const selectedRuleId = ref('')
const lorebookPolicy = ref<LorebookPolicy>('world_default')
const selectedLorebookIds = ref<string[]>([])
const aiSeed = ref('')
const seedCode = ref('')
const creatingFromSeed = ref(false)

// Step 2: Party & Room
const soloMode = ref(true)
const roomPassword = ref('')
const party = ref<PartyDraft[]>([
  { id: 'seat-1', character_name: '', race: '', class: '', background: '', control: 'human' },
])
const importEmbeddedLore = ref(true)
const ruleBuilder = ref<RuleBuilderDiscovery>({ supported: false, quickPresets: [], genericChoices: null })

// Step 3: Preferences & Style
const gameLanguage = ref<string>(locale.value)
const difficulty = ref<'easy' | 'standard' | 'hard'>('standard')
const narrativePerspective = ref<'auto' | 'immersive' | 'third_person'>('auto')
const storyMode = ref<'prose' | 'dialogue'>('prose')
const advancementMode = ref<'milestone' | 'xp'>('milestone')
const advancementAuthority = ref<'ai_gm' | 'gm'>('ai_gm')
const gmTone = ref('')
const gmVerbosity = ref('')
const gmPace = ref('')
const gmCustomInstructions = ref('')
const coverFileName = ref('')
const coverBase64 = ref('')
const coverPreview = ref('')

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
const selectedRule = computed(() => rules.value.find(r => r.rule_id === selectedRuleId.value) || null)
const selectedAdventure = computed(() => adventures.value.find(a => String(a.id || a.adventure_id) === selectedAdventureId.value) || null)
const supportsAdvancement = computed(() => {
  const caps = selectedRule.value?.ruleset_runtime?.capabilities
  return Boolean(caps?.advancement || caps?.level_up || caps?.character_advancement)
})

const displayedLorebooks = computed(() => {
  if (launchMode.value === 'template' && lorebookPolicy.value === 'world_default') return worldLorebooks.value
  return allLorebooks.value.length ? allLorebooks.value : worldLorebooks.value
})

const canLaunch = computed(() => {
  if (launchMode.value === 'seed') return Boolean(seedCode.value.trim())
  if (launchMode.value === 'adventure') return Boolean(selectedAdventureId.value && activeWorldName.value.trim())
  return Boolean(activeWorldName.value.trim())
})

const loreSummaryLabel = computed(() => {
  if (lorebookPolicy.value === 'world_default') return t('lorePolicyWorldDefault')
  if (lorebookPolicy.value === 'blank') return t('lorePolicyBlank')
  return `${t('lorePolicyCustom')} (${selectedLorebookIds.value.length})`
})

async function syncRuleBuilder() {
  if (!selectedRuleId.value) {
    ruleBuilder.value = { supported: false, quickPresets: [], genericChoices: null }
    return
  }
  ruleBuilder.value = await discoverRuleBuilder(selectedRuleId.value, gameLanguage.value)
  const validPresetIds = new Set(ruleBuilder.value.quickPresets.map(p => p.id))
  const defPreset = ruleBuilder.value.quickPresets[0]?.id || ''
  for (const seat of party.value) {
    if (!seat.preset_id || !validPresetIds.has(seat.preset_id)) seat.preset_id = defPreset || undefined
  }
}

async function loadWorldLorebooks(worldId: string) {
  if (!worldId) {
    worldLorebooks.value = []
    return
  }
  try {
    const res = await lorebookApi.books(worldId, false)
    worldLorebooks.value = res.books || res.lorebooks || []
  } catch {
    worldLorebooks.value = []
  }
}

async function loadAllLorebooks() {
  try {
    const res = await lorebookApi.books(undefined, true)
    allLorebooks.value = res.books || res.lorebooks || []
  } catch {
    allLorebooks.value = []
  }
}

function switchLaunchMode(next: LaunchMode) {
  launchMode.value = next
  if (next === 'seed') {
    step.value = 1
    return
  }
  if (next === 'template') {
    lorebookPolicy.value = selectedWorldId.value ? 'world_default' : 'blank'
    if (selectedWorldId.value) void loadWorldLorebooks(selectedWorldId.value)
  } else {
    if (lorebookPolicy.value === 'world_default') lorebookPolicy.value = 'blank'
    if (!allLorebooks.value.length) void loadAllLorebooks()
  }
}

function selectWorldTemplate(w: WorldSummary) {
  const id = String(w.id || w.world_id || '')
  const rec = w as Record<string, unknown>
  selectedWorldId.value = id
  templateWorldName.value = String(w.name || w.world_name || id)
  templateWorldDesc.value = String(w.description || '')
  lorebookPolicy.value = 'world_default'
  selectedLorebookIds.value = []
  const defRule = String(rec.default_rule || rec.recommended_rule || rec.rule_id || rec.default_rule_id || '')
  if (defRule && rules.value.some(r => r.rule_id === defRule)) selectedRuleId.value = defRule
}

function selectAdventure(advId: string) {
  selectedAdventureId.value = advId
  const adv = adventures.value.find(item => String(item.id || item.adventure_id) === advId)
  if (adv) {
    adventureWorldName.value = String(adv.title || adv.name || advId)
    adventureWorldDesc.value = String(adv.opening_prompt || adv.description || adv.summary || '')
  }
}

function toggleLorebook(id: string) {
  selectedLorebookIds.value = selectedLorebookIds.value.includes(id)
    ? selectedLorebookIds.value.filter(x => x !== id)
    : [...selectedLorebookIds.value, id]
}

async function aiCraftWorld() {
  const prompt = (aiSeed.value || customWorldName.value || customWorldDesc.value).trim()
  if (!prompt) return
  craftingWorld.value = true
  try {
    const res = await generationApi.generateWorld(prompt, gameLanguage.value)
    const w = res.world || {}
    if (res.world_name || w.world_name || w.name) customWorldName.value = String(res.world_name || w.world_name || w.name)
    if (res.opening_prompt || res.world_description || w.description) {
      customWorldDesc.value = String(res.opening_prompt || res.world_description || w.description)
    }
    toast.success(t('aiGenerateWorld'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    craftingWorld.value = false
  }
}

async function aiCraftRule() {
  const prompt = (aiSeed.value || customWorldDesc.value || customWorldName.value).trim()
  if (!prompt) return
  craftingRule.value = true
  try {
    const res = await generationApi.generateRule(prompt, gameLanguage.value)
    const rList = await catalogApi.rules()
    rules.value = rList.rules || []
    if (res.rule_id) selectedRuleId.value = res.rule_id
    toast.success(t('createCustomRule'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    craftingRule.value = false
  }
}

async function createFromSeed() {
  if (!seedCode.value.trim()) return
  creatingFromSeed.value = true
  try {
    const res = await gamesApi.createFromSeed(seedCode.value.trim())
    await gamesStore.load()
    toast.success(t('gameCreated'))
    if (res.game_key) {
      gamesStore.selectGame(res.game_key)
      void router.push({ name: 'play', query: { game: res.game_key } })
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    creatingFromSeed.value = false
  }
}

function addSeat() {
  party.value.push({ id: `seat-${Date.now().toString(36)}`, character_name: '', race: '', class: '', background: '', preset_id: ruleBuilder.value.quickPresets[0]?.id, control: 'ai' })
}

function removeSeat(id: string) {
  if (party.value.length <= 1) return
  party.value = party.value.filter(s => s.id !== id)
}

function cycleSeatControl(seat: PartyDraft) {
  const order: PartyDraft['control'][] = ['human', 'ai', 'unclaimed']
  seat.control = order[(order.indexOf(seat.control) + 1) % order.length]
}

function applyCardToSeat(seat: PartyDraft, cardId: string) {
  const card = cards.value.find(c => String(c.card_id || c.id) === cardId)
  seat.card_id = cardId || undefined
  if (!card) return
  seat.character_name = card.character_name || seat.character_name
  seat.race = card.race || ''
  seat.class = card.class || ''
  seat.background = card.background || ''
}

async function handleImportStCard(file: File) {
  try {
    const fileData = await fileToBase64(file)
    const res = await charactersApi.importCards({
      file_name: file.name,
      file_data: fileData,
      target: 'character_card',
      include_character_book: importEmbeddedLore.value,
      ...(launchMode.value === 'template' && selectedWorldId.value ? { world_id: selectedWorldId.value } : {}),
    })
    const cRes = await charactersApi.listCards()
    cards.value = cRes.cards || []
    const first = res.cards?.[0]
    if (first) {
      party.value.push({
        id: `seat-${Date.now().toString(36)}`,
        character_name: first.character_name || file.name.replace(/\.[^.]+$/, ''),
        race: first.race || '',
        class: first.class || '',
        background: first.background || '',
        card_id: String(first.card_id || first.id || ''),
        control: 'ai',
      })
    }
    toast.success(t('importSuccess'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function handleCoverPick(file: File) {
  try {
    coverFileName.value = file.name
    coverBase64.value = await fileToBase64(file)
    coverPreview.value = URL.createObjectURL(file)
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

function buildCanonicalBookBindings() {
  const pool = [...allLorebooks.value, ...worldLorebooks.value]
  return selectedLorebookIds.value.map((bookId, index) => {
    const book = pool.find(b => b.id === bookId)
    const ref = book?.ref && book.ref.source_kind && book.ref.source_id
      ? { ...book.ref, kind: 'lorebook', id: book.ref.id || bookId, digest: book.ref.digest || '' }
      : { source_kind: 'user', source_id: bookId, kind: 'lorebook', id: bookId, digest: '' }
    const isPrimary = Boolean(book?.primary) || index === 0
    return { ref, role: isPrimary ? 'primary' : 'runtime', order: isPrimary ? 100 : 110 + index }
  })
}

async function createGame() {
  if (launchMode.value === 'seed') {
    await createFromSeed()
    return
  }
  if (!activeWorldName.value.trim()) return
  creating.value = true
  try {
    const gmOverride: Record<string, string> = {}
    if (gmTone.value.trim()) gmOverride.tone = gmTone.value.trim()
    if (gmVerbosity.value.trim()) gmOverride.verbosity = gmVerbosity.value.trim()
    if (gmPace.value.trim()) gmOverride.pace = gmPace.value.trim()
    if (gmCustomInstructions.value.trim()) gmOverride.custom_instructions = gmCustomInstructions.value.trim()

    const filledSeats = party.value.filter(p => p.character_name.trim() || p.card_id || p.preset_id)
    const effectiveSeats = filledSeats.length
      ? filledSeats
      : [{ id: 'default-1', character_name: t('player'), race: '', class: '', background: '', preset_id: ruleBuilder.value.quickPresets[0]?.id, control: 'human' as const }]

    const disc = await discoverRuleBuilder(selectedRuleId.value, gameLanguage.value)
    const playersPayload: Array<Record<string, unknown>> = []
    for (let idx = 0; idx < effectiveSeats.length; idx += 1) {
      const p = effectiveSeats[idx]
      const charName = p.character_name.trim() || `${t('player')} ${idx + 1}`
      const matchedCard = p.card_id ? cards.value.find(c => String(c.card_id || c.id) === p.card_id) : null
      const cardHasAuth = Boolean((matchedCard as unknown as Record<string, unknown> | null)?.ruleset_character)
      if (disc.supported && !cardHasAuth) {
        const finalized = await finalizeAuthoritativeCharacter(selectedRuleId.value, disc, {
          presetId: p.preset_id || disc.quickPresets[0]?.id,
          name: charName,
          background: p.background.trim(),
          language: gameLanguage.value,
        })
        if (finalized) {
          playersPayload.push({ ...finalized, character_name: charName, control: p.control })
          continue
        }
      }
      playersPayload.push({
        character_name: charName,
        race: p.race.trim() || undefined,
        class: p.class.trim() || undefined,
        background: p.background.trim() || undefined,
        character_card_id: p.card_id || undefined,
        control: p.control,
      })
    }

    const isGalRule = selectedRuleId.value === 'gal_narrative'
    const backendDifficulty = difficulty.value === 'easy' ? '轻松' : difficulty.value === 'hard' ? '硬核' : '标准'
    const effectivePlayMode = isGalRule ? 'gal' : launchMode.value === 'adventure' ? 'adventure' : 'free'
    const effectiveSolo = isGalRule ? true : soloMode.value
    const nameTrim = activeWorldName.value.trim()
    const descTrim = activeWorldDesc.value.trim()

    const payload: Record<string, unknown> = {
      game_name: nameTrim,
      world_name: nameTrim,
      description: descTrim || undefined,
      opening_prompt: descTrim || undefined,
      rule_id: selectedRuleId.value,
      play_mode: effectivePlayMode,
      adventure_id: launchMode.value === 'adventure' ? selectedAdventureId.value || undefined : undefined,
      language: gameLanguage.value,
      difficulty: backendDifficulty,
      narrative_perspective: narrativePerspective.value,
      story_mode: storyMode.value,
      advancement_mode: supportsAdvancement.value ? advancementMode.value : 'milestone',
      advancement_authority: supportsAdvancement.value ? advancementAuthority.value : 'ai_gm',
      gm_style_override: Object.keys(gmOverride).length ? gmOverride : undefined,
      solo: effectiveSolo,
      solo_mode: effectiveSolo,
      room_password: !effectiveSolo && roomPassword.value.trim() ? roomPassword.value.trim() : undefined,
      players: playersPayload,
      character_name: playersPayload[0]?.character_name || undefined,
      character_card_id: playersPayload[0]?.character_card_id || undefined,
    }

    if (launchMode.value === 'template' && selectedWorldId.value) {
      if (lorebookPolicy.value === 'blank') {
        const blankWorldId = `${selectedWorldId.value}_blank_${Date.now()}`
        payload.source_world_id = selectedWorldId.value
        payload.world_id = blankWorldId
        payload.create_lorebook = true
        payload.blank_lorebook = true
        payload.world_ref = { source_kind: 'world', source_id: blankWorldId, kind: 'world', id: blankWorldId, digest: '' }
      } else {
        payload.world_id = selectedWorldId.value
        payload.create_lorebook = false
        if (lorebookPolicy.value === 'custom') payload.book_bindings = buildCanonicalBookBindings()
      }
    } else {
      const customId = `custom_${Date.now()}`
      payload.world_id = customId
      payload.custom_world = true
      payload.create_lorebook = false
      if (lorebookPolicy.value === 'custom' && selectedLorebookIds.value.length) {
        payload.book_bindings = buildCanonicalBookBindings()
      } else {
        payload.blank_lorebook = true
      }
    }

    const res = await gamesApi.create(payload)
    if (res.game_key && coverBase64.value) {
      await gamesApi.setSceneImage(res.game_key, { file_data: coverBase64.value, file_name: coverFileName.value || 'cover.jpg' }).catch(() => null)
    }
    try { localStorage.removeItem(DRAFT_KEY) } catch { /* ignore */ }
    await gamesStore.load()
    toast.success(t('gameCreated'))
    if (res.game_key) {
      gamesStore.selectGame(res.game_key)
      void router.push({ name: 'play', query: { game: res.game_key } })
    } else {
      void router.push('/overview')
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    creating.value = false
  }
}

function saveDraft() {
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify({
      step: step.value, launchMode: launchMode.value, selectedWorldId: selectedWorldId.value,
      templateWorldName: templateWorldName.value, templateWorldDesc: templateWorldDesc.value,
      customWorldName: customWorldName.value, customWorldDesc: customWorldDesc.value,
      selectedAdventureId: selectedAdventureId.value, adventureWorldName: adventureWorldName.value, adventureWorldDesc: adventureWorldDesc.value,
      selectedRuleId: selectedRuleId.value, lorebookPolicy: lorebookPolicy.value, selectedLorebookIds: selectedLorebookIds.value,
      gameLanguage: gameLanguage.value, difficulty: difficulty.value, narrativePerspective: narrativePerspective.value,
      storyMode: storyMode.value, gmTone: gmTone.value, gmVerbosity: gmVerbosity.value, gmPace: gmPace.value,
      gmCustomInstructions: gmCustomInstructions.value, soloMode: soloMode.value, party: party.value,
    }))
  } catch { /* ignore */ }
}

function restoreDraft() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY)
    if (!raw) return
    const d = JSON.parse(raw) as Record<string, unknown>
    if (d.launchMode === 'template' || d.launchMode === 'custom' || d.launchMode === 'adventure' || d.launchMode === 'seed') launchMode.value = d.launchMode
    if (typeof d.selectedWorldId === 'string') selectedWorldId.value = d.selectedWorldId
    if (typeof d.templateWorldName === 'string') templateWorldName.value = d.templateWorldName
    if (typeof d.templateWorldDesc === 'string') templateWorldDesc.value = d.templateWorldDesc
    if (typeof d.customWorldName === 'string') customWorldName.value = d.customWorldName
    if (typeof d.customWorldDesc === 'string') customWorldDesc.value = d.customWorldDesc
    if (typeof d.selectedAdventureId === 'string') selectedAdventureId.value = d.selectedAdventureId
    if (typeof d.adventureWorldName === 'string') adventureWorldName.value = d.adventureWorldName
    if (typeof d.adventureWorldDesc === 'string') adventureWorldDesc.value = d.adventureWorldDesc
    if (typeof d.selectedRuleId === 'string' && d.selectedRuleId) selectedRuleId.value = d.selectedRuleId
    if (d.lorebookPolicy === 'world_default' || d.lorebookPolicy === 'blank' || d.lorebookPolicy === 'custom') lorebookPolicy.value = d.lorebookPolicy
    if (Array.isArray(d.selectedLorebookIds)) selectedLorebookIds.value = d.selectedLorebookIds.map(String)
    if (typeof d.gameLanguage === 'string' && d.gameLanguage) gameLanguage.value = d.gameLanguage
    if (d.difficulty === 'easy' || d.difficulty === 'standard' || d.difficulty === 'hard') difficulty.value = d.difficulty
    if (d.narrativePerspective === 'auto' || d.narrativePerspective === 'immersive' || d.narrativePerspective === 'third_person') narrativePerspective.value = d.narrativePerspective
    if (d.storyMode === 'prose' || d.storyMode === 'dialogue') storyMode.value = d.storyMode
    if (typeof d.gmTone === 'string') gmTone.value = d.gmTone
    if (typeof d.gmVerbosity === 'string') gmVerbosity.value = d.gmVerbosity
    if (typeof d.gmPace === 'string') gmPace.value = d.gmPace
    if (typeof d.gmCustomInstructions === 'string') gmCustomInstructions.value = d.gmCustomInstructions
    if (typeof d.soloMode === 'boolean') soloMode.value = d.soloMode
    if (Array.isArray(d.party) && d.party.length) party.value = d.party as PartyDraft[]
  } catch { /* ignore */ }
}

async function loadOptions() {
  loading.value = true
  try {
    const [r, w, a, c] = await Promise.allSettled([
      catalogApi.rules(), catalogApi.worlds(), catalogApi.adventures(), charactersApi.listCards(), settingsStore.load().catch(() => null),
    ])
    if (r.status === 'fulfilled') {
      rules.value = r.value.rules || []
      if (!selectedRuleId.value && rules.value.length) selectedRuleId.value = rules.value[0].rule_id
    }
    if (w.status === 'fulfilled') worlds.value = w.value.templates || w.value.worlds || []
    if (a.status === 'fulfilled') adventures.value = a.value.adventures || []
    if (c.status === 'fulfilled') cards.value = c.value.cards || []

    const qAdv = String(route.query.adventure_id || '')
    const qWorld = String(route.query.world || route.query.world_id || '')
    const qSeed = String(route.query.seed || '')
    if (qSeed) {
      launchMode.value = 'seed'
      seedCode.value = qSeed
    } else if (qAdv) {
      launchMode.value = 'adventure'
      selectAdventure(qAdv)
      lorebookPolicy.value = 'blank'
    } else if (qWorld) {
      const matched = worlds.value.find(item => String(item.id || item.world_id) === qWorld)
      if (matched) {
        launchMode.value = 'template'
        selectWorldTemplate(matched)
      }
    } else if (launchMode.value === 'template' && !selectedWorldId.value && worlds.value.length) {
      selectWorldTemplate(worlds.value[0])
    }
    await Promise.allSettled([loadWorldLorebooks(selectedWorldId.value), loadAllLorebooks()])
  } finally {
    loading.value = false
  }
}

watch(selectedWorldId, (id) => { void loadWorldLorebooks(id) })
watch(lorebookPolicy, (pol) => { if (pol === 'custom' && !allLorebooks.value.length) void loadAllLorebooks() })
watch([selectedRuleId, gameLanguage], () => { void syncRuleBuilder() }, { immediate: true })
watch(
  [step, launchMode, selectedWorldId, templateWorldName, templateWorldDesc, customWorldName, customWorldDesc, selectedAdventureId, adventureWorldName, adventureWorldDesc, selectedRuleId, lorebookPolicy, selectedLorebookIds, gameLanguage, difficulty, narrativePerspective, storyMode, gmTone, gmVerbosity, gmPace, gmCustomInstructions, soloMode, party],
  saveDraft,
  { deep: true },
)

onMounted(() => {
  restoreDraft()
  void loadOptions()
})
</script>

<template>
  <DfPageShell eyebrow="NEW CAMPAIGN" :title="t('createNewGame')" :subtitle="t('createGameSubtitle')">
    <template #leading>
      <DfButton size="icon" variant="outline" @click="router.push('/overview')"><ArrowLeft class="h-4 w-4" /></DfButton>
    </template>

    <div v-if="!aiConfigured" class="rounded-2xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
      <span class="inline-flex items-center gap-2 text-[var(--warning)] font-medium"><AlertTriangle class="h-4 w-4 shrink-0" /><span>{{ t('quickAiSetupSubtitle') }}</span></span>
      <DfButton size="xs" variant="primary" @click="router.push('/settings')">{{ t('quickAiSetup') }}</DfButton>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-[248px_minmax(0,1fr)] gap-5 items-start">
      <!-- Left 3-Step Rail + Always-On Live Summary -->
      <aside class="lg:sticky lg:top-6 space-y-4">
        <nav v-if="launchMode !== 'seed'" class="df-glass-panel rounded-2xl p-2.5 space-y-1">
          <button
            v-for="item in ([
              { n: 1 as const, label: t('createStepWorld') },
              { n: 2 as const, label: t('createStepParty') },
              { n: 3 as const, label: t('createStepPrefs') },
            ])"
            :key="item.n"
            type="button"
            class="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-xs font-medium text-left transition-colors cursor-pointer"
            :class="step === item.n ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] border border-[var(--accent-border)] font-semibold' : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]'"
            @click="step = item.n"
          >
            <span class="h-6 w-6 rounded-full grid place-items-center text-[11px] font-mono shrink-0" :class="step === item.n ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-bold' : step > item.n ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'">
              <Check v-if="step > item.n" class="h-3.5 w-3.5" />
              <span v-else>{{ item.n }}</span>
            </span>
            <span class="truncate">{{ item.label }}</span>
          </button>
        </nav>

        <div class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2 text-xs">
          <strong class="block text-[11px] uppercase tracking-wider text-[var(--accent-strong)]">{{ t('currentCampaign') }}</strong>
          <div class="space-y-1 text-[var(--text-secondary)]">
            <p class="font-semibold text-[var(--text-primary)] truncate">{{ launchMode === 'seed' ? (seedCode.trim() || t('launchModeSeed')) : (activeWorldName.trim() || t('unnamedAdventure')) }}</p>
            <template v-if="launchMode !== 'seed'">
              <p class="truncate">{{ selectedRule ? resolveRuleTitle(selectedRule as unknown as Record<string, unknown>, locale, selectedRuleId) : (selectedRuleId || '—') }}</p>
              <p class="truncate">{{ t('lorebook') }} · {{ loreSummaryLabel }}</p>
              <p>{{ soloMode ? t('soloMode') : t('multiplayerMode') }} · {{ party.length }} {{ t('player') }}</p>
            </template>
          </div>
          <DfButton size="sm" variant="primary" class="w-full mt-2" :loading="creating || creatingFromSeed" :disabled="!canLaunch" @click="createGame">
            <Sparkles class="h-3.5 w-3.5" /><span>{{ t('startAdventure') }}</span>
          </DfButton>
        </div>
      </aside>

      <!-- Main Content Card -->
      <section class="df-glass-panel rounded-2xl p-5 md:p-6 space-y-6">
        <!-- STEP 1: Single Clean 4-Way Launch Mode + World + Ruleset + Lorebook -->
        <template v-if="step === 1">
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <button
              v-for="m in ([
                { id: 'template' as const, label: t('launchModeTemplate'), icon: Compass },
                { id: 'custom' as const, label: t('launchModeCustom'), icon: Sparkles },
                { id: 'adventure' as const, label: t('launchModeAdventure'), icon: ScrollText },
                { id: 'seed' as const, label: t('launchModeSeed'), icon: KeyRound },
              ])"
              :key="m.id"
              type="button"
              class="h-10 px-3 rounded-xl border text-xs font-semibold inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
              :class="launchMode === m.id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
              @click="switchLaunchMode(m.id)"
            >
              <component :is="m.icon" class="h-3.5 w-3.5 shrink-0" /><span class="truncate">{{ m.label }}</span>
            </button>
          </div>

          <!-- Launch Mode 4: Standalone Seed Launch -->
          <div v-if="launchMode === 'seed'" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-5 space-y-3">
            <h3 class="text-sm font-bold text-[var(--text-primary)]">{{ t('seedLaunchTitle') }}</h3>
            <p class="text-xs text-[var(--text-muted)]">{{ t('seedLaunchHint') }}</p>
            <div class="flex flex-col sm:flex-row gap-2">
              <DfInput v-model="seedCode" :placeholder="t('seedCodePlaceholder')" class="flex-1" @keydown.enter.prevent="createFromSeed" />
              <DfButton size="md" variant="primary" :loading="creatingFromSeed" :disabled="!seedCode.trim()" @click="createFromSeed">
                <Sparkles class="h-4 w-4" /><span>{{ t('startAdventure') }}</span>
              </DfButton>
            </div>
          </div>

          <template v-else>
            <!-- Launch Mode 1: World Templates -->
            <CreateCatalogPickers v-if="launchMode === 'template'" section="worlds" :worlds="worlds" :selected-world-id="selectedWorldId" @select-world="selectWorldTemplate" />

            <!-- Launch Mode 2: Custom World + Inline Collapsible AI Craft Helper -->
            <div v-else-if="launchMode === 'custom'" class="rounded-xl border border-[var(--accent-border)]/70 bg-[var(--accent-soft)]/30 p-3.5 space-y-2.5">
              <button type="button" class="w-full flex items-center justify-between gap-2 text-xs font-semibold text-[var(--accent-strong)] cursor-pointer" @click="aiAssistOpen = !aiAssistOpen">
                <span class="inline-flex items-center gap-1.5"><Wand2 class="h-3.5 w-3.5" /><span>{{ t('aiAssistToggle') }}</span></span>
                <ChevronUp v-if="aiAssistOpen" class="h-4 w-4" /><ChevronDown v-else class="h-4 w-4" />
              </button>
              <template v-if="aiAssistOpen">
                <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('aiAssistHint') }}</p>
                <div class="flex flex-col sm:flex-row gap-2">
                  <DfInput v-model="aiSeed" :placeholder="t('openingPromptPlaceholder')" class="flex-1" @keydown.enter.prevent="aiCraftWorld" />
                  <DfButton size="sm" variant="primary" :loading="craftingWorld" @click="aiCraftWorld">{{ t('aiGenerateWorld') }}</DfButton>
                  <DfButton size="sm" variant="outline" :loading="craftingRule" @click="aiCraftRule">{{ t('createCustomRule') }}</DfButton>
                </div>
              </template>
            </div>

            <!-- Launch Mode 3: Adventure Module -->
            <div v-else-if="launchMode === 'adventure'" class="space-y-2">
              <DfSectionLink to="/adventures" :action-label="t('manageAndEdit')"><span>{{ t('adventuresLibrary') }}</span></DfSectionLink>
              <select :value="selectedAdventureId" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)]" @change="selectAdventure(($event.target as HTMLSelectElement).value)">
                <option value="">{{ t('none') }}</option>
                <option v-for="adv in adventures" :key="String(adv.id || adv.adventure_id)" :value="String(adv.id || adv.adventure_id)">{{ adv.name || adv.title || adv.id }}</option>
              </select>
              <p v-if="selectedAdventure?.description" class="text-xs text-[var(--text-muted)] leading-relaxed">{{ selectedAdventure.description }}</p>
            </div>

            <!-- World Name & Opening Premise (Cleanly scoped per mode) -->
            <div class="space-y-3">
              <div class="space-y-1.5">
                <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('adventureName') }}</label>
                <DfInput v-model="activeWorldName" :placeholder="t('worldNamePlaceholder')" />
              </div>
              <div class="space-y-1.5">
                <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('openingPrompt') }}</label>
                <textarea v-model="activeWorldDesc" rows="3" :placeholder="t('openingPromptPlaceholder')" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
              </div>
            </div>

            <!-- Ruleset Picker -->
            <CreateCatalogPickers section="rules" :rules="rules" :selected-rule-id="selectedRuleId" @select-rule="selectedRuleId = $event" />

            <!-- Context-Aware Lorebook Policy & Picker -->
            <CreateCatalogPickers
              section="lorebooks"
              :lorebooks="displayedLorebooks"
              :selected-lorebook-ids="selectedLorebookIds"
              :selected-world-id="selectedWorldId"
              :has-world-default-lore="launchMode === 'template' && Boolean(selectedWorldId)"
              :lorebook-policy="lorebookPolicy"
              @update:lorebook-policy="lorebookPolicy = $event"
              @toggle-lorebook="toggleLorebook"
            />
          </template>
        </template>

        <!-- STEP 2: Party Roster & Room Multiplayer -->
        <CreatePartyStep
          v-else-if="step === 2"
          :party="party"
          :cards="cards"
          :rule-builder="ruleBuilder"
          :solo-mode="soloMode"
          :room-password="roomPassword"
          :import-embedded-lore="importEmbeddedLore"
          @update:solo-mode="soloMode = $event"
          @update:room-password="roomPassword = $event"
          @update:import-embedded-lore="importEmbeddedLore = $event"
          @add-seat="addSeat"
          @remove-seat="removeSeat"
          @cycle-control="cycleSeatControl"
          @apply-card="applyCardToSeat"
          @import-st="handleImportStCard"
        />

        <!-- STEP 3: Optional Preferences, Style, Advancement & Cover -->
        <CreatePrefsStep
          v-else
          :game-language="gameLanguage"
          :difficulty="difficulty"
          :narrative-perspective="narrativePerspective"
          :story-mode="storyMode"
          :supports-advancement="supportsAdvancement"
          :advancement-mode="advancementMode"
          :advancement-authority="advancementAuthority"
          :gm-tone="gmTone"
          :gm-verbosity="gmVerbosity"
          :gm-pace="gmPace"
          :gm-custom-instructions="gmCustomInstructions"
          :cover-file-name="coverFileName"
          :cover-preview="coverPreview"
          @update:game-language="gameLanguage = $event"
          @update:difficulty="difficulty = $event"
          @update:narrative-perspective="narrativePerspective = $event"
          @update:story-mode="storyMode = $event"
          @update:advancement-mode="advancementMode = $event"
          @update:advancement-authority="advancementAuthority = $event"
          @update:gm-tone="gmTone = $event"
          @update:gm-verbosity="gmVerbosity = $event"
          @update:gm-pace="gmPace = $event"
          @update:gm-custom-instructions="gmCustomInstructions = $event"
          @pick-cover="handleCoverPick"
        />

        <!-- Wizard Footer -->
        <footer v-if="launchMode !== 'seed'" class="flex items-center justify-between pt-4 border-t border-[var(--border-subtle)]">
          <DfButton v-if="step > 1" variant="outline" @click="step = (step - 1) as 1 | 2 | 3">
            <ArrowLeft class="h-4 w-4" /><span>{{ t('previous') || 'Back' }}</span>
          </DfButton>
          <DfButton v-else variant="ghost" @click="router.push('/overview')">{{ t('cancel') }}</DfButton>
          <div class="flex items-center gap-2">
            <DfButton v-if="step < 3" variant="primary" @click="step = (step + 1) as 1 | 2 | 3">
              <span>{{ t('next') || 'Next' }}</span><ArrowRight class="h-4 w-4" />
            </DfButton>
            <DfButton v-else variant="primary" size="lg" :loading="creating" :disabled="!canLaunch" @click="createGame">
              <Sparkles class="h-4 w-4" /><span>{{ t('startAdventure') }}</span>
            </DfButton>
          </div>
        </footer>
      </section>
    </div>
  </DfPageShell>
</template>
