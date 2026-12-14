<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  ImagePlus,
  KeyRound,
  Plus,
  Sparkles,
  Trash2,
  Upload,
  User,
  Users,
  Wand2,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSectionLink from '@/components/ui/DfSectionLink.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import CreateCatalogPickers from './CreateCatalogPickers.vue'
import { catalogApi, charactersApi, gamesApi, generationApi, lorebookApi } from '@/api/endpoints'
import { discoverRuleBuilder, finalizeAuthoritativeCharacter, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { errorMessage } from '@/api/client'
import { fileToBase64 } from '@/api/sceneImages'
import type { CharacterCard, LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { LOCALE_OPTIONS, useAppLocale } from '@/lib/i18n'
import { resolveRuleTitle } from '@/lib/ruleDisplay'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

interface PartyDraft {
  id: string
  character_name: string
  race: string
  class: string
  background: string
  card_id?: string
  preset_id?: string
  control: 'human' | 'ai' | 'unclaimed'
}

const DRAFT_KEY = 'df_v3_create_wizard_draft'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const gamesStore = useGamesStore()
const settingsStore = useSettingsStore()
const toast = useToastStore()

const step = ref<1 | 2 | 3 | 4>(1)
const rules = ref<RuleSummary[]>([])
const worlds = ref<WorldSummary[]>([])
const adventures = ref<Array<Record<string, unknown>>>([])
const lorebooks = ref<LorebookCard[]>([])
const cards = ref<CharacterCard[]>([])

const loading = ref(false)
const creating = ref(false)
const craftingWorld = ref(false)
const craftingRule = ref(false)

// Step 1: World, Mode, Ruleset, Lorebooks, Language & Seed
const worldMode = ref<'template' | 'custom' | 'ai'>('template')
const playMode = ref<'free' | 'adventure'>('free')
const selectedAdventureId = ref('')
const worldName = ref('')
const worldDescription = ref('')
const selectedRuleId = ref('')
const selectedWorldId = ref('')
const selectedLorebookIds = ref<string[]>([])
const gameLanguage = ref<string>(locale.value)
const aiSeed = ref('')
const seedCode = ref('')
const creatingFromSeed = ref(false)

// Step 2: Tone, Difficulty, Perspective, Advancement, Lorebook Source, Multiplayer, Cover
const difficulty = ref<'easy' | 'standard' | 'hard'>('standard')
const narrativePerspective = ref<'auto' | 'immersive' | 'third_person'>('auto')
const storyMode = ref<'prose' | 'dialogue'>('prose')
const advancementMode = ref<'milestone' | 'xp'>('milestone')
const advancementAuthority = ref<'ai_gm' | 'gm'>('ai_gm')
const lorebookSource = ref<'world' | 'blank' | 'create'>('world')
const gmTone = ref('')
const gmVerbosity = ref('')
const gmPace = ref('')
const gmCustomInstructions = ref('')
const soloMode = ref(true)
const roomPassword = ref('')
const coverFileName = ref('')
const coverBase64 = ref('')
const coverPreview = ref('')
const coverInput = ref<HTMLInputElement | null>(null)

// Step 3: Multi-seat Party Roster + SillyTavern import
const party = ref<PartyDraft[]>([
  { id: 'seat-1', character_name: '', race: '', class: '', background: '', control: 'human' },
])
const importEmbeddedLore = ref(true)
const stImportInput = ref<HTMLInputElement | null>(null)
const ruleBuilder = ref<RuleBuilderDiscovery>({ supported: false, quickPresets: [], genericChoices: null })

async function syncRuleBuilder() {
  if (!selectedRuleId.value) {
    ruleBuilder.value = { supported: false, quickPresets: [], genericChoices: null }
    return
  }
  ruleBuilder.value = await discoverRuleBuilder(selectedRuleId.value, gameLanguage.value)
  if (ruleBuilder.value.quickPresets.length) {
    const defPreset = ruleBuilder.value.quickPresets[0].id
    for (const seat of party.value) {
      if (!seat.preset_id) seat.preset_id = defPreset
    }
  }
}

const aiConfigured = computed(() => Boolean(settingsStore.config.llm_provider_ref && settingsStore.config.model))
const selectedRule = computed(() => rules.value.find(r => r.rule_id === selectedRuleId.value) || null)
const selectedAdventure = computed(() => adventures.value.find(a => String(a.id || a.adventure_id) === selectedAdventureId.value) || null)

function saveDraft() {
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify({
      step: step.value,
      worldMode: worldMode.value,
      playMode: playMode.value,
      selectedAdventureId: selectedAdventureId.value,
      worldName: worldName.value,
      worldDescription: worldDescription.value,
      selectedRuleId: selectedRuleId.value,
      selectedWorldId: selectedWorldId.value,
      selectedLorebookIds: selectedLorebookIds.value,
      gameLanguage: gameLanguage.value,
      difficulty: difficulty.value,
      narrativePerspective: narrativePerspective.value,
      storyMode: storyMode.value,
      gmTone: gmTone.value,
      gmVerbosity: gmVerbosity.value,
      gmPace: gmPace.value,
      gmCustomInstructions: gmCustomInstructions.value,
      soloMode: soloMode.value,
      party: party.value,
    }))
  } catch { /* ignore */ }
}

function restoreDraft() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY)
    if (!raw) return
    const d = JSON.parse(raw) as Record<string, unknown>
    if (d.worldMode === 'template' || d.worldMode === 'custom' || d.worldMode === 'ai') worldMode.value = d.worldMode
    if (d.playMode === 'free' || d.playMode === 'adventure') playMode.value = d.playMode
    if (typeof d.selectedAdventureId === 'string') selectedAdventureId.value = d.selectedAdventureId
    if (typeof d.worldName === 'string') worldName.value = d.worldName
    if (typeof d.worldDescription === 'string') worldDescription.value = d.worldDescription
    if (typeof d.selectedRuleId === 'string' && d.selectedRuleId) selectedRuleId.value = d.selectedRuleId
    if (typeof d.selectedWorldId === 'string') selectedWorldId.value = d.selectedWorldId
    if (Array.isArray(d.selectedLorebookIds)) selectedLorebookIds.value = d.selectedLorebookIds.map(String)
    if (typeof d.gameLanguage === 'string' && d.gameLanguage) gameLanguage.value = d.gameLanguage
    if (d.difficulty === 'easy' || d.difficulty === 'standard' || d.difficulty === 'hard') difficulty.value = d.difficulty
    if (d.narrativePerspective === 'auto' || d.narrativePerspective === 'immersive' || d.narrativePerspective === 'third_person') {
      narrativePerspective.value = d.narrativePerspective
    }
    if (d.storyMode === 'prose' || d.storyMode === 'dialogue') storyMode.value = d.storyMode
    if (typeof d.gmTone === 'string') gmTone.value = d.gmTone
    if (typeof d.gmVerbosity === 'string') gmVerbosity.value = d.gmVerbosity
    if (typeof d.gmPace === 'string') gmPace.value = d.gmPace
    if (typeof d.gmCustomInstructions === 'string') gmCustomInstructions.value = d.gmCustomInstructions
    if (typeof d.soloMode === 'boolean') soloMode.value = d.soloMode
    if (Array.isArray(d.party) && d.party.length) party.value = d.party as PartyDraft[]
  } catch { /* ignore */ }
}

async function loadLorebooksForWorld() {
  try {
    const res = await lorebookApi.books(selectedWorldId.value || undefined)
    lorebooks.value = res.books || res.lorebooks || []
  } catch {
    lorebooks.value = []
  }
}

async function loadOptions() {
  loading.value = true
  try {
    const [r, w, a, c] = await Promise.allSettled([
      catalogApi.rules(),
      catalogApi.worlds(),
      catalogApi.adventures(),
      charactersApi.listCards(),
      settingsStore.load().catch(() => null),
    ])
    if (r.status === 'fulfilled') {
      rules.value = r.value.rules || []
      if (!selectedRuleId.value && rules.value.length) selectedRuleId.value = rules.value[0].rule_id
    }
    if (w.status === 'fulfilled') worlds.value = w.value.templates || w.value.worlds || []
    if (a.status === 'fulfilled') adventures.value = a.value.adventures || []
    if (c.status === 'fulfilled') cards.value = c.value.cards || []
    // Apply deep-link query parameters from Modules Store / Adventures / Worlds
    const qAdv = String(route.query.adventure_id || '')
    const qWorld = String(route.query.world || route.query.world_id || '')
    const qSeed = String(route.query.seed || '')
    if (qAdv) {
      playMode.value = 'adventure'
      selectedAdventureId.value = qAdv
      const matchedAdv = adventures.value.find(item => String(item.id || item.adventure_id) === qAdv)
      if (matchedAdv && !worldName.value) worldName.value = String(matchedAdv.title || matchedAdv.name || qAdv)
    }
    if (qWorld) {
      const matchedWorld = worlds.value.find(item => String(item.id || item.world_id) === qWorld)
      if (matchedWorld) selectWorldTemplate(matchedWorld)
    }
    if (qSeed) seedCode.value = qSeed
    await loadLorebooksForWorld()
  } finally {
    loading.value = false
  }
}

function selectWorldTemplate(w: WorldSummary) {
  const id = String(w.id || w.world_id || '')
  const rec = w as Record<string, unknown>
  selectedWorldId.value = id
  if (w.name || w.world_name) worldName.value = String(w.name || w.world_name)
  if (w.description) worldDescription.value = String(w.description)
  const defRule = String(rec.default_rule || rec.recommended_rule || rec.rule_id || rec.default_rule_id || '')
  if (defRule && rules.value.some(r => r.rule_id === defRule)) {
    selectedRuleId.value = defRule
  }
}

function toggleLorebook(id: string) {
  if (selectedLorebookIds.value.includes(id)) {
    selectedLorebookIds.value = selectedLorebookIds.value.filter(x => x !== id)
  } else {
    selectedLorebookIds.value = [...selectedLorebookIds.value, id]
  }
}

async function aiCraftWorld() {
  const prompt = (aiSeed.value || worldName.value || worldDescription.value).trim()
  if (!prompt) return
  craftingWorld.value = true
  try {
    const res = await generationApi.generateWorld(prompt, gameLanguage.value)
    const w = res.world || {}
    if (res.world_name || w.world_name || w.name) worldName.value = String(res.world_name || w.world_name || w.name)
    if (res.opening_prompt || res.world_description || w.description) {
      worldDescription.value = String(res.opening_prompt || res.world_description || w.description)
    }
    toast.success(t('aiGenerateWorld'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    craftingWorld.value = false
  }
}

async function aiCraftRule() {
  const prompt = (aiSeed.value || worldDescription.value || worldName.value).trim()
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

async function handleCoverSelect(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  try {
    coverFileName.value = file.name
    coverBase64.value = await fileToBase64(file)
    coverPreview.value = URL.createObjectURL(file)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    ;(e.target as HTMLInputElement).value = ''
  }
}

function addSeat() {
  party.value.push({
    id: `seat-${Date.now().toString(36)}`,
    character_name: '',
    race: '',
    class: '',
    background: '',
    control: soloMode.value ? 'ai' : 'unclaimed',
  })
}

function removeSeat(id: string) {
  if (party.value.length <= 1) return
  party.value = party.value.filter(s => s.id !== id)
}

function cycleSeatControl(seat: PartyDraft) {
  const order: Array<'human' | 'ai' | 'unclaimed'> = ['human', 'ai', 'unclaimed']
  seat.control = order[(order.indexOf(seat.control) + 1) % order.length]
}

function applyCardToSeat(seat: PartyDraft, cardId: string) {
  seat.card_id = cardId || undefined
  const card = cards.value.find(c => String(c.card_id || c.id) === cardId)
  if (!card) return
  seat.character_name = card.character_name || seat.character_name
  seat.race = card.race || ''
  seat.class = card.class || ''
  seat.background = card.background || ''
}

async function handleImportStCard(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  try {
    const fileData = await fileToBase64(file)
    const res = await charactersApi.importCards({
      file_name: file.name,
      file_data: fileData,
      target: 'character_card',
      include_character_book: importEmbeddedLore.value,
      ...(selectedWorldId.value ? { world_id: selectedWorldId.value } : {}),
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
  } finally {
    ;(e.target as HTMLInputElement).value = ''
  }
}

async function createGame() {
  if (!worldName.value.trim()) return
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
      const cardHasAuthoritative = Boolean((matchedCard as unknown as Record<string, unknown> | null)?.ruleset_character)
      if (disc.supported && !cardHasAuthoritative) {
        const finalized = await finalizeAuthoritativeCharacter(selectedRuleId.value, disc, {
          presetId: p.preset_id || disc.quickPresets[0]?.id,
          name: charName,
          background: p.background.trim(),
          language: gameLanguage.value,
        })
        if (finalized) {
          playersPayload.push({
            ...finalized,
            character_name: charName,
            control: p.control,
          })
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
    const effectivePlayMode = isGalRule ? 'gal' : playMode.value
    const effectiveSolo = isGalRule ? true : soloMode.value

    const payload: Record<string, unknown> = {
      game_name: worldName.value.trim(),
      world_name: worldName.value.trim(),
      description: worldDescription.value.trim() || undefined,
      opening_prompt: worldDescription.value.trim() || undefined,
      custom_world: worldMode.value === 'custom' ? true : undefined,
      world_id: worldMode.value === 'template' ? selectedWorldId.value || undefined : undefined,
      rule_id: selectedRuleId.value,
      play_mode: effectivePlayMode,
      adventure_id: effectivePlayMode === 'adventure' ? selectedAdventureId.value || undefined : undefined,
      lorebook_ids: selectedLorebookIds.value.length ? selectedLorebookIds.value : undefined,
      book_bindings: selectedLorebookIds.value.length
        ? selectedLorebookIds.value.map(bookId => ({ book_id: bookId }))
        : undefined,
      language: gameLanguage.value,
      difficulty: backendDifficulty,
      narrative_perspective: narrativePerspective.value,
      story_mode: storyMode.value,
      advancement_mode: advancementMode.value,
      advancement_authority: advancementAuthority.value,
      blank_lorebook: lorebookSource.value === 'blank',
      create_lorebook: lorebookSource.value === 'create',
      gm_style_override: Object.keys(gmOverride).length ? gmOverride : undefined,
      solo: effectiveSolo,
      solo_mode: effectiveSolo,
      room_password: !effectiveSolo && roomPassword.value.trim() ? roomPassword.value.trim() : undefined,
      players: playersPayload,
      character_name: playersPayload[0]?.character_name || undefined,
      character_card_id: playersPayload[0]?.character_card_id || undefined,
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

watch(selectedWorldId, () => { void loadLorebooksForWorld() })
watch([selectedRuleId, gameLanguage], () => { void syncRuleBuilder() }, { immediate: true })
watch(
  [step, worldMode, playMode, selectedAdventureId, worldName, worldDescription, selectedRuleId, selectedWorldId, selectedLorebookIds, gameLanguage, difficulty, narrativePerspective, storyMode, gmTone, gmVerbosity, gmPace, gmCustomInstructions, soloMode, party],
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
      <DfButton size="icon" variant="outline" @click="router.push('/overview')">
        <ArrowLeft class="h-4 w-4" />
      </DfButton>
    </template>

    <!-- AI Not Configured Banner -->
    <div
      v-if="!aiConfigured"
      class="rounded-2xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs"
    >
      <span class="inline-flex items-center gap-2 text-[var(--warning)] font-medium">
        <AlertTriangle class="h-4 w-4 shrink-0" />
        <span>{{ t('quickAiSetupSubtitle') }}</span>
      </span>
      <DfButton size="xs" variant="primary" @click="router.push('/settings')">{{ t('quickAiSetup') }}</DfButton>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-[240px_minmax(0,1fr)] gap-5 items-start">
      <!-- Left Step Rail + Live Summary -->
      <aside class="lg:sticky lg:top-6 space-y-4">
        <nav class="df-glass-panel rounded-2xl p-2.5 space-y-1">
          <button
            v-for="item in ([
              { n: 1 as const, label: t('worldsTitle') + ' & ' + t('ruleset') },
              { n: 2 as const, label: t('tabSessionPrefs') },
              { n: 3 as const, label: t('party') },
              { n: 4 as const, label: t('startAdventure') },
            ])"
            :key="item.n"
            type="button"
            class="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-xs font-medium text-left transition-colors cursor-pointer"
            :class="step === item.n
              ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] border border-[var(--accent-border)] font-semibold'
              : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]'"
            @click="step = item.n"
          >
            <span
              class="h-6 w-6 rounded-full grid place-items-center text-[11px] font-mono shrink-0"
              :class="step === item.n ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-bold' : step > item.n ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
            >
              <Check v-if="step > item.n" class="h-3.5 w-3.5" />
              <span v-else>{{ item.n }}</span>
            </span>
            <span class="truncate">{{ item.label }}</span>
          </button>
        </nav>

        <!-- Live Campaign Summary -->
        <div class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2 text-xs">
          <strong class="block text-[11px] uppercase tracking-wider text-[var(--accent-strong)]">{{ t('currentCampaign') }}</strong>
          <div class="space-y-1 text-[var(--text-secondary)]">
            <p class="font-semibold text-[var(--text-primary)] truncate">{{ worldName.trim() || t('unnamedAdventure') }}</p>
            <p class="truncate">{{ selectedRule ? resolveRuleTitle(selectedRule as unknown as Record<string, unknown>, locale, selectedRuleId) : (selectedRuleId || '—') }}</p>
            <p>{{ soloMode ? t('soloMode') : t('multiplayerMode') }} · {{ party.length }} {{ t('player') }}</p>
            <p v-if="selectedLorebookIds.length">{{ t('lorebook') }}: {{ selectedLorebookIds.length }}</p>
          </div>
          <DfButton
            size="sm"
            variant="primary"
            class="w-full mt-2"
            :loading="creating"
            :disabled="!worldName.trim()"
            @click="createGame"
          >
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('startAdventure') }}</span>
          </DfButton>
        </div>
      </aside>

      <!-- Main Step Content -->
      <section class="df-glass-panel rounded-2xl p-5 md:p-6 space-y-6">
        <!-- STEP 1: World Mode, Play Mode, Ruleset, Lorebooks, Seed -->
        <template v-if="step === 1">
          <!-- Mode Pills + Seed Code -->
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 text-xs">
              <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="worldMode === 'template' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="worldMode = 'template'">{{ t('chooseTemplate') }}</button>
              <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="worldMode === 'custom' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="worldMode = 'custom'">{{ t('customWorld') }}</button>
              <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="worldMode === 'ai' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="worldMode = 'ai'">{{ t('aiGenerateWorld') }}</button>
            </div>
            <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 text-xs">
              <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="playMode === 'free' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="playMode = 'free'">{{ t('freeSandboxMode') }}</button>
              <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="playMode === 'adventure' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="playMode = 'adventure'">{{ t('adventuresLibrary') }}</button>
            </div>
          </div>

          <!-- AI World & Rule Studio -->
          <div v-if="worldMode === 'ai'" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-4 space-y-2.5">
            <div class="flex items-center gap-2 text-xs font-semibold text-[var(--accent-strong)]">
              <Wand2 class="h-4 w-4" />
              <span>{{ t('aiGenerateWorld') }}</span>
            </div>
            <div class="flex flex-col sm:flex-row gap-2">
              <DfInput v-model="aiSeed" :placeholder="t('openingPromptPlaceholder')" class="flex-1" @keydown.enter.prevent="aiCraftWorld" />
              <DfButton size="sm" variant="primary" :loading="craftingWorld" @click="aiCraftWorld">{{ t('aiGenerateWorld') }}</DfButton>
              <DfButton size="sm" variant="outline" :loading="craftingRule" @click="aiCraftRule">{{ t('createCustomRule') }}</DfButton>
            </div>
          </div>

          <!-- Adventure Pack Selector -->
          <div v-if="playMode === 'adventure'" class="space-y-2">
            <DfSectionLink to="/adventures" :action-label="t('manageAndEdit')">
              <span>{{ t('adventuresLibrary') }}</span>
            </DfSectionLink>
            <select v-model="selectedAdventureId" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)]">
              <option value="">{{ t('none') }}</option>
              <option v-for="adv in adventures" :key="String(adv.id || adv.adventure_id)" :value="String(adv.id || adv.adventure_id)">{{ adv.name || adv.title || adv.id }}</option>
            </select>
            <p v-if="selectedAdventure?.description" class="text-xs text-[var(--text-muted)] leading-relaxed">{{ selectedAdventure.description }}</p>
          </div>

          <!-- World Templates -->
          <CreateCatalogPickers
            v-if="worldMode === 'template'"
            section="worlds"
            :worlds="worlds"
            :selected-world-id="selectedWorldId"
            @select-world="selectWorldTemplate"
          />

          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div class="space-y-1.5">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('adventureName') }}</label>
              <DfInput v-model="worldName" :placeholder="t('worldNamePlaceholder')" />
            </div>
            <div class="space-y-1.5">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('language') }}</label>
              <DfSelect v-model="gameLanguage" size="md">
                <option v-for="opt in LOCALE_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
              </DfSelect>
            </div>
          </div>

          <div class="space-y-1.5">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('openingPrompt') }}</label>
            <textarea
              v-model="worldDescription"
              rows="3"
              :placeholder="t('openingPromptPlaceholder')"
              class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
            />
          </div>

          <!-- Ruleset Cards -->
          <CreateCatalogPickers
            section="rules"
            :rules="rules"
            :selected-rule-id="selectedRuleId"
            @select-rule="selectedRuleId = $event"
          />

          <!-- Lorebooks Checklist -->
          <CreateCatalogPickers
            section="lorebooks"
            :lorebooks="lorebooks"
            :selected-lorebook-ids="selectedLorebookIds"
            :selected-world-id="selectedWorldId"
            @toggle-lorebook="toggleLorebook"
          />

          <!-- Seed Code Quick Launch -->
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 flex flex-wrap items-center gap-2">
            <KeyRound class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
            <DfInput v-model="seedCode" :placeholder="t('seedCodePlaceholder')" class="flex-1 min-w-[180px]" />
            <DfButton size="sm" variant="outline" :loading="creatingFromSeed" :disabled="!seedCode.trim()" @click="createFromSeed">{{ t('startAdventure') }}</DfButton>
          </div>
        </template>

        <!-- STEP 2: Difficulty, Perspective, Story Mode, GM Style, Multiplayer & Cover -->
        <template v-else-if="step === 2">
          <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div class="space-y-1.5">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('difficultyLabel') }}</label>
              <DfSelect v-model="difficulty" size="sm">
                <option value="easy">{{ t('difficultyEasy') }}</option>
                <option value="standard">{{ t('difficultyStandard') }}</option>
                <option value="hard">{{ t('difficultyHard') }}</option>
              </DfSelect>
            </div>
            <div class="space-y-1.5">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('narrativePerspectiveLabel') }}</label>
              <DfSelect v-model="narrativePerspective" size="sm">
                <option value="auto">{{ t('perspectiveAuto') }}</option>
                <option value="immersive">{{ t('perspectiveImmersive') }}</option>
                <option value="third_person">{{ t('perspectiveThird') }}</option>
              </DfSelect>
            </div>
            <div class="space-y-1.5">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('storyModeLabel') }}</label>
              <DfSelect v-model="storyMode" size="sm">
                <option value="prose">{{ t('storyModeProse') }}</option>
                <option value="dialogue">{{ t('storyModeDialogue') }}</option>
              </DfSelect>
            </div>
          </div>

          <!-- Advancement & Lorebook Source Strategy -->
          <div class="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div class="space-y-1.5">
              <DfSectionLink :to="{ name: 'lorebook', query: selectedWorldId ? { world: selectedWorldId } : {} }" :action-label="t('manageAndEdit')">
                <span>{{ t('lorebook') }}</span>
              </DfSectionLink>
              <DfSelect v-model="lorebookSource" size="sm">
                <option value="world">{{ t('worldsTitle') }}</option>
                <option value="blank">{{ t('clear') }}</option>
                <option value="create">{{ t('createLorebook') }}</option>
              </DfSelect>
            </div>
            <div class="space-y-1.5">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('rulesetAdvApply') }}</label>
              <DfSelect v-model="advancementMode" size="sm">
                <option value="milestone">Milestone</option>
                <option value="xp">XP</option>
              </DfSelect>
            </div>
            <div class="space-y-1.5">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('gmWorkbench') }}</label>
              <DfSelect v-model="advancementAuthority" size="sm">
                <option value="ai_gm">AI GM</option>
                <option value="gm">GM</option>
              </DfSelect>
            </div>
          </div>

          <!-- GM Style Overrides -->
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-4 space-y-3">
            <h3 class="text-xs font-semibold text-[var(--accent-strong)]">{{ t('gmWorkbench') }}</h3>
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <DfInput v-model="gmTone" :placeholder="t('gmTonePlaceholder')" />
              <DfInput v-model="gmVerbosity" :placeholder="t('gmVerbosityPlaceholder')" />
              <DfInput v-model="gmPace" :placeholder="t('gmPacePlaceholder')" />
            </div>
            <textarea
              v-model="gmCustomInstructions"
              rows="2"
              :placeholder="t('gmCustomInstructionsPlaceholder')"
              class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 text-xs text-[var(--text-primary)] outline-none"
            />
          </div>

          <!-- Solo vs Multiplayer + Room Password -->
          <div class="space-y-3">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('playMode') }}</label>
            <div class="grid grid-cols-2 gap-3 max-w-md">
              <button
                type="button"
                class="h-11 rounded-xl border flex items-center justify-center gap-2 text-xs font-semibold cursor-pointer"
                :class="soloMode ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
                @click="soloMode = true"
              >
                <User class="h-4 w-4" /><span>{{ t('soloMode') }}</span>
              </button>
              <button
                type="button"
                class="h-11 rounded-xl border flex items-center justify-center gap-2 text-xs font-semibold cursor-pointer"
                :class="!soloMode ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
                @click="soloMode = false"
              >
                <Users class="h-4 w-4" /><span>{{ t('multiplayerMode') }}</span>
              </button>
            </div>
            <div v-if="!soloMode" class="max-w-md space-y-1">
              <label class="text-xs text-[var(--text-secondary)]">{{ t('roomPasswordLabel') }}</label>
              <DfInput v-model="roomPassword" type="password" :placeholder="t('optional')" />
            </div>
          </div>

          <!-- Custom Cover Upload -->
          <div class="space-y-2">
            <input ref="coverInput" type="file" accept="image/*" class="hidden" @change="handleCoverSelect" />
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('changeCover') }} ({{ t('optional') }})</label>
            <div class="flex items-center gap-3">
              <DfButton size="sm" variant="outline" @click="coverInput?.click()">
                <ImagePlus class="h-4 w-4" /><span>{{ t('uploadPortrait') }}</span>
              </DfButton>
              <span v-if="coverFileName" class="text-xs text-[var(--accent-strong)] truncate">{{ coverFileName }}</span>
            </div>
            <img v-if="coverPreview" :src="coverPreview" alt="cover" class="h-28 w-48 object-cover rounded-xl border border-[var(--border-subtle)]" />
          </div>
        </template>

        <!-- STEP 3: Party Roster & Seat Control + Library/SillyTavern Import -->
        <template v-else-if="step === 3">
          <input ref="stImportInput" type="file" accept=".json,.png,application/json,image/png" class="hidden" @change="handleImportStCard" />
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('party') }} ({{ party.length }})</h3>
            <div class="flex flex-wrap items-center gap-2">
              <label class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)] cursor-pointer">
                <input v-model="importEmbeddedLore" type="checkbox" class="accent-[var(--accent)]" />
                <span>{{ t('lorebook') }}</span>
              </label>
              <DfButton size="xs" variant="ghost" @click="router.push('/characters')">
                <Users class="h-3.5 w-3.5" /><span>{{ t('characterManagement') }}</span>
              </DfButton>
              <DfButton size="xs" variant="outline" @click="stImportInput?.click()">
                <Upload class="h-3.5 w-3.5" /><span>SillyTavern PNG/JSON</span>
              </DfButton>
              <DfButton size="xs" variant="primary" @click="addSeat">
                <Plus class="h-3.5 w-3.5" /><span>{{ t('player') }}</span>
              </DfButton>
            </div>
          </div>

          <div class="space-y-3">
            <article
              v-for="(seat, idx) in party"
              :key="seat.id"
              class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3"
            >
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div v-if="ruleBuilder.quickPresets.length && !seat.card_id" class="w-full mb-1.5 flex flex-wrap items-center gap-1.5">
                  <span class="text-[11px] font-medium text-[var(--accent-strong)]">{{ t('chooseTemplate') }}:</span>
                  <button
                    v-for="preset in ruleBuilder.quickPresets"
                    :key="preset.id"
                    type="button"
                    class="h-6 px-2 rounded-md border text-[11px] cursor-pointer transition-colors"
                    :class="(seat.preset_id || ruleBuilder.quickPresets[0]?.id) === preset.id
                      ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
                    @click="seat.preset_id = preset.id"
                  >
                    {{ preset.name }}
                  </button>
                </div>
                <span class="text-xs font-bold text-[var(--accent-strong)]">#{{ idx + 1 }}</span>
                <div class="flex items-center gap-2">
                  <button
                    type="button"
                    class="h-7 px-2.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[11px] font-mono uppercase text-[var(--accent-strong)] cursor-pointer"
                    @click="cycleSeatControl(seat)"
                  >
                    {{ seat.control }}
                  </button>
                  <select
                    v-if="cards.length"
                    :value="seat.card_id || ''"
                    class="h-7 max-w-[180px] rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)]"
                    @change="applyCardToSeat(seat, ($event.target as HTMLSelectElement).value)"
                  >
                    <option value="">{{ t('sharedCharacterLibrary') }}…</option>
                    <option v-for="c in cards" :key="String(c.card_id || c.id)" :value="String(c.card_id || c.id)">{{ c.character_name }}</option>
                  </select>
                  <button
                    v-if="party.length > 1"
                    type="button"
                    class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer"
                    @click="removeSeat(seat.id)"
                  >
                    <Trash2 class="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
              <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                <DfInput v-model="seat.character_name" :placeholder="t('characterNamePlaceholder')" />
                <DfInput v-model="seat.race" :placeholder="t('originIdentity')" />
                <DfInput v-model="seat.class" :placeholder="t('classRole')" />
              </div>
              <textarea
                v-model="seat.background"
                rows="2"
                :placeholder="t('background')"
                class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 text-xs text-[var(--text-primary)] outline-none"
              />
            </article>
          </div>
        </template>

        <!-- STEP 4: Final Summary & Launch -->
        <template v-else>
          <div class="rounded-2xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/70 p-5 space-y-3 text-xs">
            <h3 class="df-display text-lg font-bold text-[var(--text-primary)]">{{ worldName || '—' }}</h3>
            <p v-if="worldDescription" class="text-[var(--text-secondary)] leading-relaxed">{{ worldDescription }}</p>
            <div class="grid grid-cols-2 sm:grid-cols-3 gap-3 pt-2 border-t border-[var(--border-subtle)]">
              <div><span class="block text-[var(--text-muted)]">{{ t('ruleset') }}</span><strong class="text-[var(--text-primary)]">{{ selectedRule ? resolveRuleTitle(selectedRule as unknown as Record<string, unknown>, locale, selectedRuleId) : selectedRuleId }}</strong></div>
              <div><span class="block text-[var(--text-muted)]">{{ t('playMode') }}</span><strong class="text-[var(--text-primary)]">{{ soloMode ? t('soloMode') : t('multiplayerMode') }}</strong></div>
              <div><span class="block text-[var(--text-muted)]">{{ t('language') }}</span><strong class="text-[var(--text-primary)]">{{ gameLanguage }}</strong></div>
              <div><span class="block text-[var(--text-muted)]">{{ t('difficultyLabel') }}</span><strong class="text-[var(--text-primary)]">{{ difficulty === 'easy' ? t('difficultyEasy') : difficulty === 'hard' ? t('difficultyHard') : t('difficultyStandard') }}</strong></div>
              <div><span class="block text-[var(--text-muted)]">{{ t('narrativePerspectiveLabel') }}</span><strong class="text-[var(--text-primary)]">{{ narrativePerspective === 'immersive' ? t('perspectiveImmersive') : narrativePerspective === 'third_person' ? t('perspectiveThird') : t('perspectiveAuto') }}</strong></div>
              <div><span class="block text-[var(--text-muted)]">{{ t('party') }}</span><strong class="text-[var(--text-primary)]">{{ party.length }}</strong></div>
            </div>
          </div>
        </template>

        <!-- Wizard Footer Controls -->
        <footer class="flex items-center justify-between pt-4 border-t border-[var(--border-subtle)]">
          <DfButton v-if="step > 1" variant="outline" @click="step = (step - 1) as 1 | 2 | 3 | 4">
            <ArrowLeft class="h-4 w-4" /><span>{{ t('previous') || 'Back' }}</span>
          </DfButton>
          <DfButton v-else variant="ghost" @click="router.push('/overview')">{{ t('cancel') }}</DfButton>

          <div class="flex items-center gap-2">
            <DfButton v-if="step < 4" variant="primary" @click="step = (step + 1) as 1 | 2 | 3 | 4">
              <span>{{ t('next') || 'Next' }}</span><ArrowRight class="h-4 w-4" />
            </DfButton>
            <DfButton v-else variant="primary" size="lg" :loading="creating" :disabled="!worldName.trim()" @click="createGame">
              <Sparkles class="h-4 w-4" /><span>{{ t('startAdventure') }}</span>
            </DfButton>
          </div>
        </footer>
      </section>
    </div>
  </DfPageShell>
</template>
