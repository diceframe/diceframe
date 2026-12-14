<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { CharacterPortrait } from '@/api/types'
import PortraitImage from '@/components/PortraitImage.vue'
import { resolveBuiltinPortrait } from '@/utils/portraits'
import {
  generateCastEnsembleOnServer,
  generateLoreOnServer,
  generateNpcOnServer,
  generateScenarioOnServer,
  parseLoreTextOnServer,
} from '../api'
import { renderHd2dPreviewDataUrl } from '../hd2d/hd2dPreview'
import { townSound } from '../sound'
import { useTownStore } from '../store'
import type {
  DfCharacterCardPreview,
  PlayerOrigin,
  TownAvatarStats,
  TownCastDraft,
  TownCustomLoreEntry,
  TownPlayerProfile,
  TownRuleSystem,
  TownScenarioKind,
  TownSkillName,
  TownStoryteller,
  TownThemeSummary,
} from '../types'
import { randomSeedCode } from '../worldSeed'
import TownIcon from './TownIcon.vue'

const props = defineProps<{
  initialThemeId?: string
}>()

const emit = defineEmits<{
  close: []
  created: [townId: string]
}>()

const store = useTownStore()

type StudioTab = 'mode' | 'cast' | 'story' | 'rules'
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
const activeLoreDrawer = ref<'none' | 'manual' | 'ai' | 'df'>('none')
const loreTitle = ref('')
const loreKeywords = ref('')
const loreBody = ref('')
const loreAiTopic = ref('')
const generatingLore = ref(false)
const selectedLorebooks = ref<string[]>([])

const selectedDfLorebookObjs = computed(() =>
  store.dfLorebooks.filter((lb) => selectedLorebooks.value.includes(lb.id)),
)

function toggleLoreDrawer(kind: 'manual' | 'ai' | 'df') {
  townSound.click()
  activeLoreDrawer.value = activeLoreDrawer.value === kind ? 'none' : kind
}

function tweakBuiltinScenario() {
  townSound.click()
  customScenarioTitle.value = activeThemeObj.value?.scenarioTitle || activeThemeObj.value?.name || ''
  customScenarioHook.value = activeThemeObj.value?.scenarioHook || activeThemeObj.value?.subtitle || ''
  scenarioSource.value = 'custom'
}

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
const storytellers: TownStoryteller[] = ['peaceful', 'dramatic', 'randy']
const scenarioKinds: TownScenarioKind[] = ['mystery', 'werewolf', 'battle_royale', 'council_vote', 'relic_hunt', 'slice_of_life']
const hd2dTopologies = ['river_valley', 'snow_hollow', 'island_ring', 'peninsula', 'twin_rivers', 'ring_town'] as const

// Live Animated 21-Frame Hero & Resident Canvases
const heroCanvas = ref<HTMLCanvasElement | null>(null)
const npcCanvas = ref<HTMLCanvasElement | null>(null)
let heroImg: CanvasImageSource | null = null
let npcImg: CanvasImageSource | null = null
let npcLoadedUrl = ''
let heroTimer: number | null = null
let heroFrame = 0

const origins: PlayerOrigin[] = ['farmer', 'merchant', 'miner']
const ruleSystems: TownRuleSystem[] = ['d20', 'd100', 'narrative']
const skillList: TownSkillName[] = ['perception', 'insight', 'persuasion', 'stealth']

const STYLE_SWATCHES: Record<string, [string, string, string]> = {
  watercolor_rpg: ['#d4a656', '#6da353', '#3b82a6'],
  ink_wuxia: ['#2d6a6e', '#d99b43', '#e8e0cc'],
  cozy_ghibli: ['#74b45e', '#f2c96b', '#6cb6d8'],
  steampunk_brass: ['#b68436', '#6d4c3d', '#3e4c5e'],
  dark_gothic: ['#334155', '#52796f', '#c99738'],
}

const activeThemeObj = computed(() => store.themes.find((t) => t.id === themeId.value) ?? store.themes[0] ?? null)

const liveHd2dPreviewUrl = computed(() =>
  renderHd2dPreviewDataUrl(themeId.value, hd2dTopology.value, seed.value.trim() || 'SEED-1', 460, 250),
)

function themeCardPreview(th: TownThemeSummary): string {
  return renderHd2dPreviewDataUrl(th.id, th.defaultTopology, th.default_seed || 'CARD-1', 360, 190)
}

const activeAtmosphere = computed(
  () => store.copy.v4.openingAtmospheres.find((a) => a.id === atmosphereId.value) ?? store.copy.v4.openingAtmospheres[0],
)

const orderedWardrobe = computed(() => {
  const list = [...store.wardrobe]
  list.sort((a, b) => (a.worldId === themeId.value ? 0 : 1) - (b.worldId === themeId.value ? 0 : 1))
  return list
})

const editingNpc = computed(() => castList.value.find((n) => n.id === editingNpcId.value) ?? null)

// Visual skin gallery modal (hover-to-animate live sprite picker for both Hero & NPCs)
const skinGalleryOpen = ref(false)
const skinGalleryTarget = ref<'hero' | 'npc'>('hero')
const skinGalleryWorld = ref<string>('all')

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

function withSpriteCacheBust(url: string): string {
  if (url.startsWith('/v2-assets/town-assets/worlds/') && !url.includes('?')) {
    return `${url}?v=px3`
  }
  return url
}

function loadNpcSprite(url?: string) {
  const clean = (url || '').trim()
  if (!clean) {
    npcImg = null
    npcLoadedUrl = ''
    return
  }
  if (clean === npcLoadedUrl && npcImg) return
  npcLoadedUrl = clean
  const img = new Image()
  img.crossOrigin = 'anonymous'
  img.onload = () => {
    if (npcLoadedUrl === clean) {
      npcImg = img
    }
  }
  img.src = withSpriteCacheBust(clean)
}

watch(
  () => editingNpc.value?.spriteSheetUrl,
  (url) => {
    loadNpcSprite(url)
  },
  { immediate: true },
)

function loadHeroSprite(url: string, fallbackPortrait?: string) {
  if (!url) return
  selectedSkinUrl.value = url
  if (fallbackPortrait && !playerAvatarUrl.value) {
    playerAvatarUrl.value = fallbackPortrait
  }
  const img = new Image()
  img.crossOrigin = 'anonymous'
  img.onload = () => {
    if (selectedSkinUrl.value === url) {
      heroImg = img
    }
  }
  img.src = withSpriteCacheBust(url)
}

function cycleHeroSkin(delta: number) {
  const list = orderedWardrobe.value
  if (!list.length) return
  townSound.click()
  const idx = Math.max(0, list.findIndex((w) => w.spriteSheetUrl === selectedSkinUrl.value))
  const next = list[(idx + delta + list.length) % list.length]
  loadHeroSprite(next.spriteSheetUrl)
  if (!playerAvatarUrl.value.startsWith('/api/town/custom-portraits/')) {
    playerAvatarUrl.value = next.portraitUrl
  }
}

function drawSheetPreview(canvas: HTMLCanvasElement | null, img: CanvasImageSource | null, frameCol: number, shadowRadius: number) {
  if (!canvas) return
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.save()
  ctx.fillStyle = 'rgba(0, 0, 0, 0.24)'
  ctx.beginPath()
  ctx.ellipse(canvas.width / 2, canvas.height - 12, shadowRadius, Math.round(shadowRadius * 0.28), 0, 0, Math.PI * 2)
  ctx.fill()
  ctx.restore()
  if (!img) return
  ctx.imageSmoothingEnabled = false
  const drawH = canvas.height - 6
  const drawW = Math.round((drawH * 170) / 204)
  const dx = Math.round((canvas.width - drawW) / 2)
  ctx.drawImage(img, frameCol * 170, 1 * 204, 170, 204, dx, 2, drawW, drawH)
}

function tickHeroCanvas() {
  const col = heroFrame % 6
  heroFrame = (heroFrame + 1) % 6
  drawSheetPreview(heroCanvas.value, heroImg, col, 34)
  drawSheetPreview(npcCanvas.value, npcImg, col, 24)
}

function loadDefaultCastForTheme(tid: string) {
  const th = store.themes.find((t) => t.id === tid)
  const raw = th?.defaultCast ?? []
  castList.value = raw.map((c) => ({ ...c }))
  editingNpcId.value = castList.value[0]?.id ?? ''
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

async function handleHeroPortraitUpload(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  uploadingHeroPortrait.value = true
  try {
    const url = await store.uploadCustomPortraitFile(file)
    if (url) {
      playerAvatarUrl.value = url
      useTokenMode.value = true
    } else {
      store.notify(store.copy.v4.uploadFailedToast)
    }
  } finally {
    uploadingHeroPortrait.value = false
    input.value = ''
  }
}

async function handleHeroSpriteUpload(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  uploadingHeroSprite.value = true
  try {
    const res = await store.uploadCustomSpriteFile(file)
    if (res?.spriteSheetUrl) {
      useTokenMode.value = false
      loadHeroSprite(res.spriteSheetUrl)
      if (!playerAvatarUrl.value.startsWith('/api/town/custom-portraits/')) {
        playerAvatarUrl.value = res.portraitUrl
      }
    } else {
      store.notify(store.copy.v4.uploadFailedToast)
    }
  } finally {
    uploadingHeroSprite.value = false
    input.value = ''
  }
}

async function handleAiGenHeroPortrait() {
  if (generatingArt.value) return
  generatingArt.value = true
  try {
    const styleObj = store.copy.v4.wizardArtStyles.find((s) => s.id === artStylePreset.value)
    const res = await store.generateTownArt({
      kind: 'portrait',
      prompt: `${playerName.value || 'Traveler'}, ${store.copy.wizardOrigins[origin.value].title}, ${townName.value || activeThemeObj.value?.name || ''}`,
      styleHint: artStyleCustomPrompt.value.trim() || styleObj?.prompt || '',
      extraInstructions: heroArtExtra.value.trim(),
    })
    if (res.ok && res.portraitUrl) {
      playerAvatarUrl.value = res.portraitUrl
      useTokenMode.value = true
    }
  } finally {
    generatingArt.value = false
  }
}

async function handleAiGenHeroSprite21() {
  if (generatingArt.value) return
  generatingArt.value = true
  try {
    const res = await store.generateTownArt({
      kind: 'sprite21',
      prompt: `${playerName.value || 'Traveler'}, ${store.copy.wizardOrigins[origin.value].title}`,
      styleHint: 'Authentic 32-bit HD-2D pixel art RPG character spritesheet in Octopath Traveler style, crisp dark ink outlines',
      extraInstructions: heroArtExtra.value.trim(),
    })
    if (res.ok && res.spriteSheetUrl) {
      useTokenMode.value = false
      loadHeroSprite(res.spriteSheetUrl)
      if (res.portraitUrl && !playerAvatarUrl.value) {
        playerAvatarUrl.value = res.portraitUrl
      }
    }
  } finally {
    generatingArt.value = false
  }
}

async function copySprite21Prompt(customLabel?: string, extraNote?: string) {
  const targetLabel = (customLabel || playerName.value || 'Traveler').trim()
  const extra = (extraNote !== undefined ? extraNote : heroArtExtra.value).trim()
  const extraClause = extra ? ` Additional appearance requirements: ${extra}.` : ''
  const promptText = `21-frame RPG character spritesheet strictly matching the exact 6x5 pose grid and facing directions in the reference image (Row 1: 6 walk-left frames; Row 2: 6 walk-down frames; Row 3: 6 walk-up frames; Row 4: 3 standing idle frames facing down, up, left; Row 5: completely empty). Character: ${targetLabel}.${extraClause} Keep identical head-to-body ratio (2.7 heads tall), consistent outfit colors and details across all 21 frames. Completely transparent background. Authentic 32-bit HD-2D pixel art RPG character spritesheet in Octopath Traveler / Triangle Strategy style, crisp 1-pixel dark ink outline, clean cel pixel shading, ZERO painterly blur, ZERO text, ZERO grid lines, ZERO floor shadows.`
  try {
    await navigator.clipboard.writeText(promptText)
    store.notify(store.copy.v4.copySpritePromptToast)
  } catch {
    store.notify(store.copy.v4.copySpritePromptToast)
  }
}

function copyNpcSprite21Prompt() {
  if (!editingNpc.value) return
  const desc = [editingNpc.value.name, editingNpc.value.roleTitle].filter(Boolean).join(', ')
  void copySprite21Prompt(desc, activeNpcArtExtra.value)
}

interface BuiltinTemplateEntry extends TownCastDraft {
  worldId: string
  worldName: string
}

const allBuiltinTemplates = computed<BuiltinTemplateEntry[]>(() => {
  const list: BuiltinTemplateEntry[] = []
  for (const th of store.themes) {
    const worldName = store.locale === 'en' ? th.name_en || th.name : th.name
    for (const c of th.defaultCast ?? []) {
      list.push({
        ...c,
        worldId: th.id,
        worldName,
      })
    }
  }
  const uniWorldName = store.copy.v4.wizardTemplateUniversalTab
  for (const w of store.wardrobe) {
    if (w.worldId !== 'universal') continue
    const isEn = store.locale === 'en'
    list.push({
      id: w.id,
      name: isEn ? w.labelEn || w.label : w.label,
      roleTitle: isEn ? w.roleTitleEn || w.roleTitle : w.roleTitle,
      personality: isEn ? w.personalityEn || w.personality || '' : w.personality || '',
      greeting: isEn ? w.greetingEn || w.greeting || '' : w.greeting || '',
      avatarUrl: w.portraitUrl,
      spriteSheetUrl: w.spriteSheetUrl,
      accentColor: w.accentColor || '#d4a656',
      worldId: 'universal',
      worldName: uniWorldName,
    })
  }
  return list
})

const filteredBuiltinTemplates = computed(() => {
  const q = npcTplQuery.value.trim().toLowerCase()
  return allBuiltinTemplates.value.filter((item) => {
    if (npcTplWorldFilter.value !== 'all' && item.worldId !== npcTplWorldFilter.value) return false
    if (!q) return true
    return `${item.name} ${item.roleTitle} ${item.personality} ${item.worldName}`.toLowerCase().includes(q)
  })
})

const filteredTplDfCards = computed(() => {
  const q = npcTplQuery.value.trim().toLowerCase()
  if (!q) return store.dfCharacters
  return store.dfCharacters.filter((c) =>
    `${c.name} ${c.roleTitle || ''} ${c.summary || ''}`.toLowerCase().includes(q),
  )
})

function applyBuiltinTemplate(tpl: BuiltinTemplateEntry) {
  if (!editingNpc.value) return
  townSound.sealContract()
  editingNpc.value.name = tpl.name
  editingNpc.value.roleTitle = tpl.roleTitle
  editingNpc.value.personality = tpl.personality
  editingNpc.value.greeting = tpl.greeting
  editingNpc.value.avatarUrl = tpl.avatarUrl
  editingNpc.value.spriteSheetUrl = tpl.spriteSheetUrl
  editingNpc.value.accentColor = tpl.accentColor || editingNpc.value.accentColor
  loadNpcSprite(tpl.spriteSheetUrl)
  showNpcTemplatePicker.value = false
  store.notify(store.copy.v4.castTplAppliedToast(tpl.name))
}

function applyDfCardToEditingNpc(card: DfCharacterCardPreview) {
  if (!editingNpc.value) return
  townSound.sealContract()
  editingNpc.value.sourceCardId = card.id
  editingNpc.value.name = (card.name || editingNpc.value.name).slice(0, 24)
  if (card.roleTitle) editingNpc.value.roleTitle = card.roleTitle.slice(0, 28)
  if (card.personality || card.summary) {
    editingNpc.value.personality = (card.personality || card.summary).slice(0, 280)
  }
  if (card.greeting) editingNpc.value.greeting = card.greeting.slice(0, 140)
  const resolvedAvatar = resolveDfCardAvatarUrl(card, editingNpc.value.avatarUrl)
  if (resolvedAvatar) editingNpc.value.avatarUrl = resolvedAvatar
  showNpcTemplatePicker.value = false
  store.notify(store.copy.v4.castTplAppliedToast(editingNpc.value.name))
}

function addBlankNpc() {
  townSound.click()
  const skin = orderedWardrobe.value[castList.value.length % Math.max(1, orderedWardrobe.value.length)]
  const fresh: TownCastDraft = {
    id: `npc-oc-${Date.now().toString(36)}`,
    name: `${store.copy.wizardPlayerNameDefault} #${castList.value.length + 1}`,
    roleTitle: store.copy.wizardOrigins[origin.value].title,
    personality: '',
    greeting: '',
    avatarUrl: skin?.portraitUrl || '',
    spriteSheetUrl: skin?.spriteSheetUrl || '',
    accentColor: '#d4a656',
  }
  castList.value.push(fresh)
  editingNpcId.value = fresh.id
}

async function handleForgeCastEnsemble() {
  if (generatingNpc.value) return
  generatingNpc.value = true
  try {
    const res = await generateCastEnsembleOnServer({
      seed: `${seed.value}-${Date.now().toString(36)}`,
      count: 6,
      themeId: themeId.value,
      language: store.locale,
    })
    if (res.ok && res.cast?.length) {
      castList.value = res.cast.map((c) => ({ ...c }))
      editingNpcId.value = castList.value[0]?.id ?? ''
    }
  } finally {
    generatingNpc.value = false
  }
}

async function handleAiGenerateNpc() {
  if (generatingNpc.value) return
  generatingNpc.value = true
  try {
    const res = await generateNpcOnServer({
      themeId: themeId.value,
      language: store.locale,
    })
    if (res.ok && res.npc) {
      castList.value.push({ ...res.npc })
      editingNpcId.value = res.npc.id
    }
  } finally {
    generatingNpc.value = false
  }
}

function removeNpcFromCast(id: string) {
  castList.value = castList.value.filter((n) => n.id !== id)
  if (editingNpcId.value === id) {
    editingNpcId.value = castList.value[0]?.id ?? ''
  }
}

function clearAllCast() {
  castList.value = []
  editingNpcId.value = ''
}

async function handleNpcPortraitUpload(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || !editingNpc.value) return
  uploadingNpcPortrait.value = true
  try {
    const url = await store.uploadCustomPortraitFile(file)
    if (url && editingNpc.value) editingNpc.value.avatarUrl = url
  } finally {
    uploadingNpcPortrait.value = false
    input.value = ''
  }
}

async function handleNpcSpriteUpload(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || !editingNpc.value) return
  uploadingNpcSprite.value = true
  try {
    const res = await store.uploadCustomSpriteFile(file)
    if (res?.spriteSheetUrl && editingNpc.value) {
      editingNpc.value.spriteSheetUrl = res.spriteSheetUrl
      loadNpcSprite(res.spriteSheetUrl)
      if (!editingNpc.value.avatarUrl) editingNpc.value.avatarUrl = res.portraitUrl
    } else {
      store.notify(store.copy.v4.uploadFailedToast)
    }
  } finally {
    uploadingNpcSprite.value = false
    input.value = ''
  }
}

async function handleAiGenNpcPortrait() {
  if (generatingArt.value || !editingNpc.value) return
  generatingArt.value = true
  try {
    const styleObj = store.copy.v4.wizardArtStyles.find((s) => s.id === artStylePreset.value)
    const res = await store.generateTownArt({
      kind: 'portrait',
      prompt: `${editingNpc.value.name}, ${editingNpc.value.roleTitle || 'villager'}, ${editingNpc.value.personality || ''}`,
      styleHint: artStyleCustomPrompt.value.trim() || styleObj?.prompt || '',
      extraInstructions: activeNpcArtExtra.value.trim(),
    })
    if (res.ok && res.portraitUrl && editingNpc.value) {
      editingNpc.value.avatarUrl = res.portraitUrl
    }
  } finally {
    generatingArt.value = false
  }
}

async function handleAiGenNpcSprite21() {
  if (generatingArt.value || !editingNpc.value) return
  generatingArt.value = true
  try {
    const res = await store.generateTownArt({
      kind: 'sprite21',
      prompt: `${editingNpc.value.name}, ${editingNpc.value.roleTitle || 'villager'}, ${editingNpc.value.personality || ''}`,
      styleHint: 'Authentic 32-bit HD-2D pixel art RPG character spritesheet in Octopath Traveler style, crisp dark ink outlines',
      extraInstructions: activeNpcArtExtra.value.trim(),
    })
    if (res.ok && res.spriteSheetUrl && editingNpc.value) {
      editingNpc.value.spriteSheetUrl = res.spriteSheetUrl
      loadNpcSprite(res.spriteSheetUrl)
      if (res.portraitUrl && !editingNpc.value.avatarUrl) {
        editingNpc.value.avatarUrl = res.portraitUrl
      }
    }
  } finally {
    generatingArt.value = false
  }
}

function selectOrigin(nextOrigin: PlayerOrigin) {
  townSound.click()
  origin.value = nextOrigin
  if (nextOrigin === 'farmer') avatarStats.value = { perception: 3, insight: 2, persuasion: 2, stealth: 2 }
  else if (nextOrigin === 'merchant') avatarStats.value = { perception: 2, insight: 3, persuasion: 4, stealth: 1 }
  else avatarStats.value = { perception: 4, insight: 2, persuasion: 1, stealth: 3 }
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

function addManualLore() {
  if (!loreBody.value.trim()) return
  customLoreEntries.value.push({
    id: `lore-${Date.now().toString(36)}`,
    title: loreTitle.value.trim() || `#${customLoreEntries.value.length + 1}`,
    keywords: loreKeywords.value
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean),
    content: loreBody.value.trim(),
    source: 'manual',
  })
  loreTitle.value = ''
  loreKeywords.value = ''
  loreBody.value = ''
  activeLoreDrawer.value = 'none'
}

function removeLore(id: string) {
  customLoreEntries.value = customLoreEntries.value.filter((e) => e.id !== id)
}

async function handleGenerateLore() {
  const topic = loreAiTopic.value.trim() || townName.value || 'Mystery Town'
  if (generatingLore.value) return
  generatingLore.value = true
  try {
    const styleObj = store.copy.v4.wizardArtStyles.find((s) => s.id === artStylePreset.value)
    const res = await generateLoreOnServer({
      topic,
      styleHint: artStyleCustomPrompt.value.trim() || styleObj?.prompt || '',
      language: store.locale,
    })
    if (res.ok && res.entries?.length) {
      customLoreEntries.value = [...customLoreEntries.value, ...res.entries]
      loreAiTopic.value = ''
      activeLoreDrawer.value = 'none'
    }
  } finally {
    generatingLore.value = false
  }
}

async function handleLoreFileUpload(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const text = await file.text()
  const entries = await parseLoreTextOnServer(text, file.name)
  if (entries.length > 0) customLoreEntries.value = [...customLoreEntries.value, ...entries]
  input.value = ''
}

async function handleGenerateScenario() {
  if (!scenarioPrompt.value.trim() || generatingScenario.value) return
  generatingScenario.value = true
  try {
    const res = await generateScenarioOnServer({
      prompt: scenarioPrompt.value.trim(),
      themeId: themeId.value,
      language: store.locale,
    })
    if (res.ok && res.scenario) {
      customScenarioTitle.value = res.scenario.title
      customScenarioHook.value = res.scenario.hook
      customScenarioPhases.value = res.scenario.phases || []
    }
  } finally {
    generatingScenario.value = false
  }
}

function toggleLorebook(worldId: string) {
  townSound.click()
  if (selectedLorebooks.value.includes(worldId)) {
    selectedLorebooks.value = selectedLorebooks.value.filter((id) => id !== worldId)
  } else {
    selectedLorebooks.value = [...selectedLorebooks.value, worldId]
  }
}

const filteredDfCards = computed(() => {
  const q = dfCardQuery.value.trim().toLowerCase()
  if (!q) return store.dfCharacters
  return store.dfCharacters.filter((c) =>
    `${c.name} ${c.roleTitle || ''} ${c.summary || ''}`.toLowerCase().includes(q),
  )
})

function isDfCardInCast(cardId: string): boolean {
  return castList.value.some((npc) => npc.sourceCardId === cardId)
}

function resolveDfCardAvatarUrl(card: DfCharacterCardPreview, fallbackUrl: string): string {
  if (card.avatarUrl) return card.avatarUrl
  if (card.portrait?.kind === 'builtin' && card.portrait.id) {
    return resolveBuiltinPortrait(card.portrait as CharacterPortrait).image
  }
  return fallbackUrl
}

function importDfCardIntoCast(card: DfCharacterCardPreview) {
  const existing = castList.value.find((npc) => npc.sourceCardId === card.id)
  if (existing) {
    townSound.click()
    editingNpcId.value = existing.id
    return
  }
  townSound.sealContract()
  const pool = orderedWardrobe.value
  const skin = pool[castList.value.length % Math.max(1, pool.length)]
  const avatarUrl = resolveDfCardAvatarUrl(card, skin?.portraitUrl || '')
  const newNpc: TownCastDraft = {
    id: `npc-df-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 5)}`,
    sourceCardId: card.id,
    name: (card.name || store.copy.wizardPlayerNameDefault).slice(0, 24),
    roleTitle: (card.roleTitle || store.copy.wizardOrigins[origin.value].title).slice(0, 28),
    personality: (card.personality || card.summary || '').slice(0, 280),
    greeting: (card.greeting || '').slice(0, 140),
    avatarUrl,
    spriteSheetUrl: skin?.spriteSheetUrl || '',
    accentColor: ['#d4a656', '#34d399', '#818cf8', '#f472b6', '#f59e0b', '#38bdf8'][castList.value.length % 6],
  }
  castList.value = [...castList.value, newNpc]
  editingNpcId.value = newNpc.id
  store.notify(store.copy.v4.castDfImportedToast(newNpc.name))
}

function setStat(skill: TownSkillName, val: number) {
  townSound.click()
  avatarStats.value[skill] = Math.max(1, Math.min(5, val))
}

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
    emit('created', created.id)
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  playerName.value = store.copy.wizardPlayerNameDefault
  await store.refreshWardrobe()
  void store.refreshDfBridges()
  void store.refreshAssetLibrary()
  void store.refreshDfAdventures()
  void store.refreshMapTemplates()
  const firstTheme =
    (props.initialThemeId && store.themes.some((t) => t.id === props.initialThemeId)
      ? props.initialThemeId
      : store.themes[0]?.id) || 'qingyun'
  applyThemeDefaults(firstTheme)
  heroTimer = window.setInterval(tickHeroCanvas, 135)
})

onBeforeUnmount(() => {
  if (heroTimer) window.clearInterval(heroTimer)
})
</script>

<template>
  <div class="town-overlay-backdrop" @click.self="emit('close')">
    <div class="tw-card folio-book">
      <!-- LEFT STAGE: Live World Postcard + Custom Avatar Portrait & Walking Hero Pedestal -->
      <aside class="folio-stage">
        <div class="stage-postcard">
          <img
            :src="liveHd2dPreviewUrl"
            :alt="townName"
            class="stage-postcard-img"
          />
          <div class="stage-postcard-veil" />
          <div class="stage-postcard-top">
            <span class="stage-seal">{{ store.copy.v4.scenarioKinds[scenarioKind].title }}</span>
            <span class="stage-seed-tag">{{ seed }}</span>
          </div>
          <div class="stage-postcard-bottom">
            <h2>{{ townName || activeThemeObj?.name }}</h2>
            <p>
              {{ store.copy.v4.hd2dTopologies[hd2dTopology]?.label || hd2dTopology }} ·
              {{
                customScenarioTitle ||
                (scenarioKind === (activeThemeObj?.defaultScenarioKind || 'mystery')
                  ? (activeThemeObj?.scenarioTitle || activeThemeObj?.subtitle)
                  : store.copy.v4.scenarioKinds[scenarioKind].title)
              }}
            </p>
          </div>
        </div>

        <!-- Live Customizable Hero Stage (Compact Layout: Portrait Token Mode + AI ArtGen + Collapsible 21-Frame) -->
        <div class="stage-hero-box">
          <div class="hero-top-flex">
            <div class="hero-portrait-col">
              <img v-if="playerAvatarUrl" :src="withSpriteCacheBust(playerAvatarUrl)" :alt="playerName" class="hero-portrait-img" />
              <div class="hero-btn-stack">
                <label class="town-btn town-btn-sm hero-upload-mini">
                  <span>{{ store.copy.v4.customUploadPortraitBtn }}</span>
                  <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingHeroPortrait" @change="handleHeroPortraitUpload" />
                </label>
                <button
                  data-df-ui="town"
                  class="town-btn town-btn-sm town-btn-brass hero-upload-mini"
                  :disabled="generatingArt"
                  @click="handleAiGenHeroPortrait"
                >
                  <TownIcon name="sparkles" :size="11" />
                  <span>{{ generatingArt ? '...' : store.copy.v4.aiGenPortraitBtn }}</span>
                </button>
              </div>
            </div>
            <div class="hero-walk-col">
              <div v-if="useTokenMode && playerAvatarUrl" class="hero-token-preview">
                <div class="token-medallion">
                  <img :src="withSpriteCacheBust(playerAvatarUrl)" :alt="playerName" />
                </div>
                <div class="token-pedestal" />
              </div>
              <template v-else>
                <div class="hero-stage-row">
                  <button data-df-ui="town" class="town-btn town-btn-icon" @click="cycleHeroSkin(-1)">&lt;</button>
                  <canvas ref="heroCanvas" width="130" height="128" class="hero-canvas" />
                  <button data-df-ui="town" class="town-btn town-btn-icon" @click="cycleHeroSkin(1)">&gt;</button>
                </div>
                <button
                  v-if="orderedWardrobe.length > 0"
                  data-df-ui="town"
                  class="town-btn town-btn-sm hero-browse-skins-btn"
                  @click="openSkinGallery('hero')"
                >
                  <TownIcon name="users" :size="12" />
                  <span>{{ store.copy.v4.browseAllSkinsBtn(orderedWardrobe.length) }}</span>
                </button>
              </template>
            </div>
          </div>

          <label class="token-mode-check">
            <input v-model="useTokenMode" type="checkbox" />
            <span>{{ store.copy.v4.tokenModeLabel }}</span>
          </label>

          <details class="advanced-sprite-box">
            <summary>{{ store.copy.v4.advancedSpriteToggle }}</summary>
            <input
              v-model="heroArtExtra"
              type="text"
              class="art-extra-input"
              :placeholder="store.copy.v4.artExtraPromptPlaceholder"
            />
            <div class="advanced-sprite-actions">
              <label class="town-btn town-btn-sm town-btn-indigo">
                <span>{{ store.copy.v4.customUploadSpriteBtn }}</span>
                <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingHeroSprite" @change="handleHeroSpriteUpload" />
              </label>
              <button
                data-df-ui="town"
                class="town-btn town-btn-sm town-btn-brass"
                :disabled="generatingArt"
                @click="handleAiGenHeroSprite21"
              >
                <TownIcon name="sparkles" :size="11" />
                <span>{{ generatingArt ? '...' : store.copy.v4.aiGenSprite21Btn }}</span>
              </button>
              <button data-df-ui="town" class="town-btn town-btn-sm" @click="copySprite21Prompt()">
                <span>{{ store.copy.v4.copySpritePromptBtn }}</span>
              </button>
              <a
                href="/v2-assets/town-assets/worlds/templates/reference-21frame.png"
                download="diceframe-21frame-template.png"
                class="town-btn town-btn-sm"
              >
                <span>{{ store.copy.v4.downloadTemplate21Btn }}</span>
              </a>
            </div>
          </details>

          <div class="hero-name-row">
            <input v-model="playerName" type="text" class="hero-name-input" :placeholder="store.copy.wizardPlayerNameDefault" />
            <select :value="origin" class="hero-origin-select" @change="selectOrigin(($event.target as HTMLSelectElement).value as PlayerOrigin)">
              <option v-for="o in origins" :key="o" :value="o">{{ store.copy.wizardOrigins[o].title }}</option>
            </select>
          </div>

          <div class="hero-pips-grid">
            <div v-for="sk in skillList" :key="sk" class="pip-row">
              <span class="pip-label">{{ store.copy.v4.skills[sk].label }}</span>
              <div class="pip-track">
                <button
                  v-for="n in 5"
                  :key="n"
                  data-df-ui="town"
                  class="pip-gem"
                  :class="{ filled: n <= avatarStats[sk] }"
                  @click="setStat(sk, n)"
                />
              </div>
              <span class="pip-num">+{{ avatarStats[sk] }}</span>
            </div>
          </div>
        </div>

        <div class="stage-launch-block">
          <div class="stage-cta-row">
            <button data-df-ui="town" class="town-btn" @click="randomizeSpark">
              <TownIcon name="dice" :size="15" />
              <span>{{ store.copy.v4.wizardRandomBtn }}</span>
            </button>
            <button
              data-df-ui="town"
              class="town-btn town-btn-brass stage-go-btn"
              :disabled="submitting"
              @click="submitCreate"
            >
              <TownIcon name="play" :size="15" />
              <span>{{ store.copy.lobbyCreateConfirm }}</span>
            </button>
          </div>
        </div>
      </aside>

      <!-- RIGHT PAGE: 4 High-Freedom Bookmarks -->
      <section class="folio-pages">
        <header class="folio-header">
          <div class="folio-title">
            <TownIcon name="sparkles" :size="18" />
            <h3>{{ store.copy.v4.wizardStudioTitle }}</h3>
          </div>
          <button data-df-ui="town" class="town-btn town-btn-sm" @click="emit('close')">
            <TownIcon name="close" :size="14" />
          </button>
        </header>

        <nav class="folio-bookmarks">
          <button data-df-ui="town" class="bookmark-tab" :class="{ active: activeTab === 'mode' }" @click="activeTab = 'mode'">
            {{ store.copy.v4.wizardTabMode }}
          </button>
          <button data-df-ui="town" class="bookmark-tab" :class="{ active: activeTab === 'cast' }" @click="activeTab = 'cast'">
            {{ store.copy.v4.wizardTabCast }} ({{ castList.length }})
          </button>
          <button data-df-ui="town" class="bookmark-tab" :class="{ active: activeTab === 'story' }" @click="activeTab = 'story'">
            {{ store.copy.v4.wizardTabStory }}
          </button>
          <button data-df-ui="town" class="bookmark-tab" :class="{ active: activeTab === 'rules' }" @click="activeTab = 'rules'">
            {{ store.copy.v4.wizardTabRules }}
          </button>
        </nav>

        <div class="folio-scroll">
          <!-- BOOKMARK 1: Pure HD-2D World Theme, Topology, Seed & Opening Atmosphere -->
          <div v-if="activeTab === 'mode'" class="folio-stack">
            <div class="world-gallery">
              <button
                v-for="th in store.themes"
                :key="th.id"
                data-df-ui="town"
                class="world-poster-btn"
                :class="{ active: themeId === th.id }"
                @click="applyThemeDefaults(th.id)"
              >
                <img :src="themeCardPreview(th)" :alt="th.name" class="poster-thumb" />
                <div class="poster-meta">
                  <strong>{{ th.name }}</strong>
                  <small>{{ th.subtitle }}</small>
                </div>
              </button>
            </div>

            <!-- HD-2D Seed Terrain Topology Selector (6 Topologies — live updates left preview!) -->
            <div class="section-block">
              <span class="block-label">{{ store.copy.v4.hd2dTopologyLabel }}</span>
              <div class="chip-wrap">
                <button
                  v-for="topo in hd2dTopologies"
                  :key="topo"
                  data-df-ui="town"
                  class="town-btn town-btn-sm"
                  :class="{ 'town-btn-brass': hd2dTopology === topo }"
                  :title="store.copy.v4.hd2dTopologies[topo]?.desc"
                  @click="hd2dTopology = topo"
                >
                  {{ store.copy.v4.hd2dTopologies[topo]?.label || topo }}
                </button>
              </div>
            </div>

            <!-- Optional Starter Map Template Selector (built-in + player-saved templates!) -->
            <div v-if="store.mapTemplates.length > 0" class="section-block">
              <span class="block-label">{{ store.copy.v4.wizardMapTemplateLabel }}</span>
              <div class="chip-wrap">
                <button
                  data-df-ui="town"
                  class="town-btn town-btn-sm"
                  :class="{ 'town-btn-brass': !selectedMapTemplateId }"
                  @click="selectedMapTemplateId = ''"
                >
                  {{ store.copy.v4.wizardMapTemplateNone }}
                </button>
                <button
                  v-for="tpl in store.mapTemplates"
                  :key="tpl.id"
                  data-df-ui="town"
                  class="town-btn town-btn-sm"
                  :class="{ 'town-btn-brass': selectedMapTemplateId === tpl.id }"
                  :title="(tpl.builtin && tpl.nameKey ? store.copy.v4.hd2dMapTemplates[tpl.nameKey]?.desc : tpl.description) || ''"
                  @click="selectedMapTemplateId = tpl.id; hd2dTopology = tpl.topology"
                >
                  {{ (tpl.builtin && tpl.nameKey ? store.copy.v4.hd2dMapTemplates[tpl.nameKey]?.label : tpl.name) || tpl.id }}
                </button>
              </div>
            </div>

            <div class="compact-strip">
              <label class="strip-field">
                <span>{{ store.copy.lobbyTownNameLabel }}</span>
                <input v-model="townName" type="text" />
              </label>
              <label class="strip-field">
                <span>{{ store.copy.lobbySeedLabel }}</span>
                <div class="inline-row">
                  <input v-model="seed" type="text" />
                  <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="seed = randomSeedCode()">
                    <TownIcon name="dice" :size="13" />
                  </button>
                </div>
              </label>
            </div>

            <!-- Real Opening Time & Weather (Directly affects Phaser weather particles & clock!) -->
            <div class="section-block">
              <span class="block-label">{{ store.copy.v4.openingAtmosphereLabel }}</span>
              <div class="chip-wrap">
                <button
                  v-for="at in store.copy.v4.openingAtmospheres"
                  :key="at.id"
                  data-df-ui="town"
                  class="town-btn town-btn-sm"
                  :class="{ 'town-btn-brass': atmosphereId === at.id }"
                  @click="atmosphereId = at.id"
                >
                  {{ at.label }}
                </button>
              </div>
            </div>

            <div class="section-block">
              <span class="block-label">{{ store.copy.v4.wizardArtStyleLabel }}</span>
              <div class="style-swatch-grid">
                <button
                  v-for="st in store.copy.v4.wizardArtStyles"
                  :key="st.id"
                  data-df-ui="town"
                  class="style-swatch-btn"
                  :class="{ active: artStylePreset === st.id }"
                  @click="artStylePreset = st.id"
                >
                  <span class="swatch-bars">
                    <i v-for="(hex, idx) in (STYLE_SWATCHES[st.id] || ['#d4a656', '#6da353', '#3b82a6'])" :key="idx" :style="{ background: hex }" />
                  </span>
                  <span>{{ st.label }}</span>
                </button>
              </div>
              <input v-model="artStyleCustomPrompt" type="text" :placeholder="store.copy.v4.wizardCustomStylePlaceholder" />
            </div>
          </div>

          <!-- BOOKMARK 2: FULL FREE CAST CUSTOMIZATION (Edit/Delete/Add/AI-Spark/Portrait/21-Frame Sprite!) -->
          <div v-if="activeTab === 'cast'" class="folio-stack">
            <div class="cast-toolbar">
              <span class="block-label">{{ store.copy.v4.castRosterTitle(castList.length) }}</span>
              <div class="chip-wrap">
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="addBlankNpc">
                  <TownIcon name="plus" :size="12" />
                  <span>{{ store.copy.v4.castAddBlankBtn }}</span>
                </button>
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-indigo" :disabled="generatingNpc" @click="handleAiGenerateNpc">
                  <TownIcon name="sparkles" :size="12" />
                  <span>{{ store.copy.v4.castAiGenBtn }}</span>
                </button>
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" :disabled="generatingNpc" @click="handleForgeCastEnsemble">
                  <TownIcon name="dice" :size="12" />
                  <span>{{ store.copy.v4.castForgeEnsembleBtn }}</span>
                </button>
                <button
                  data-df-ui="town"
                  class="town-btn town-btn-sm"
                  :class="{ 'town-btn-brass': showDfCardPicker }"
                  @click="showDfCardPicker = !showDfCardPicker"
                >
                  <TownIcon name="card" :size="12" />
                  <span>{{ store.copy.v4.castImportDfBtn }} ({{ store.dfCharacters.length }})</span>
                </button>
                <button data-df-ui="town" class="town-btn town-btn-sm" @click="clearAllCast">
                  {{ store.copy.v4.castClearAllBtn }}
                </button>
                <button data-df-ui="town" class="town-btn town-btn-sm" @click="loadDefaultCastForTheme(themeId)">
                  {{ store.copy.v4.castRestoreDefaultBtn }}
                </button>
              </div>
            </div>

            <!-- DiceFrame Character Card Importer Panel -->
            <div v-if="showDfCardPicker" class="df-picker-box">
              <div class="df-picker-head">
                <strong>
                  <TownIcon name="card" :size="13" />
                  <span>{{ store.copy.v4.castDfPickerTitle }} ({{ store.dfCharacters.length }})</span>
                </strong>
                <button data-df-ui="town" class="town-btn town-btn-sm" @click="showDfCardPicker = false">
                  <TownIcon name="close" :size="12" />
                </button>
              </div>
              <p v-if="store.dfCharacters.length === 0" class="muted-note">
                {{ store.copy.v4.castDfEmptyHint }}
              </p>
              <template v-else>
                <input
                  v-model="dfCardQuery"
                  type="text"
                  class="df-picker-search"
                  :placeholder="store.copy.v4.castDfSearchPlaceholder"
                />
                <p v-if="filteredDfCards.length === 0" class="muted-note">
                  {{ store.copy.v4.castDfNoMatch }}
                </p>
                <div v-else class="df-picker-grid">
                  <div
                    v-for="card in filteredDfCards"
                    :key="card.id"
                    class="df-card-tile"
                    :class="{ added: isDfCardInCast(card.id) }"
                  >
                    <img v-if="card.avatarUrl" :src="card.avatarUrl" :alt="card.name" class="df-card-ava" />
                    <PortraitImage
                      v-else-if="card.portrait"
                      :portrait="(card.portrait as CharacterPortrait)"
                      :name="card.name"
                      :size="36"
                      class="df-card-ava-comp"
                    />
                    <span v-else class="df-card-ava fallback">{{ card.name.slice(0, 1) }}</span>
                    <div class="df-card-meta">
                      <strong>{{ card.name }}</strong>
                      <small>{{ card.roleTitle || card.summary || 'DiceFrame' }}</small>
                    </div>
                    <button
                      data-df-ui="town"
                      class="town-btn town-btn-sm"
                      :class="isDfCardInCast(card.id) ? 'town-btn-green' : 'town-btn-brass'"
                      @click="importDfCardIntoCast(card)"
                    >
                      <span>{{ isDfCardInCast(card.id) ? store.copy.v4.castDfAddedBadge : store.copy.v4.castDfAddBtn }}</span>
                    </button>
                  </div>
                </div>
              </template>
            </div>

            <div v-if="castList.length === 0" class="story-scroll-card">
              <p>{{ store.copy.v4.castEmptyHint }}</p>
            </div>

            <div v-else class="cast-studio-split">
              <!-- Roster List -->
              <div class="cast-list-col">
                <button
                  v-for="npc in castList"
                  :key="npc.id"
                  data-df-ui="town"
                  class="cast-roster-btn"
                  :class="{ active: editingNpcId === npc.id }"
                  @click="editingNpcId = npc.id"
                >
                  <img v-if="npc.avatarUrl" :src="npc.avatarUrl" :alt="npc.name" class="cast-ava-sm" />
                  <span v-else class="cast-ava-fallback">{{ npc.name.slice(0, 1) }}</span>
                  <div class="cast-roster-meta">
                    <strong>{{ npc.name }}</strong>
                    <small>{{ npc.roleTitle }}</small>
                  </div>
                </button>
              </div>

              <!-- Selected Resident Full Editor -->
              <div v-if="editingNpc" class="cast-editor-card">
                <div class="cast-editor-head">
                  <strong>{{ store.copy.v4.castEditTitle }} · {{ editingNpc.name }}</strong>
                  <div class="cast-editor-head-actions">
                    <button
                      data-df-ui="town"
                      class="town-btn town-btn-sm"
                      :class="{ 'town-btn-brass': showNpcTemplatePicker }"
                      @click="showNpcTemplatePicker = !showNpcTemplatePicker"
                    >
                      <TownIcon name="book" :size="12" />
                      <span>{{ store.copy.v4.castPickTemplateBtn }}</span>
                    </button>
                    <button data-df-ui="town" class="town-btn town-btn-sm town-btn-danger" @click="removeNpcFromCast(editingNpc.id)">
                      <span>{{ store.copy.v4.castDeleteBtn }}</span>
                    </button>
                  </div>
                </div>

                <!-- Inline Character Template Picker (Preset Residents + DF Character Cards) -->
                <div v-if="showNpcTemplatePicker" class="cast-tpl-drawer">
                  <div class="cast-tpl-top">
                    <div class="chip-wrap">
                      <button
                        data-df-ui="town"
                        class="town-btn town-btn-sm"
                        :class="{ 'town-btn-brass': npcTplTab === 'builtin' }"
                        @click="npcTplTab = 'builtin'"
                      >
                        <span>{{ store.copy.v4.castTplTabBuiltin }} ({{ allBuiltinTemplates.length }})</span>
                      </button>
                      <button
                        data-df-ui="town"
                        class="town-btn town-btn-sm"
                        :class="{ 'town-btn-brass': npcTplTab === 'df' }"
                        @click="npcTplTab = 'df'"
                      >
                        <span>{{ store.copy.v4.castTplTabDf }} ({{ store.dfCharacters.length }})</span>
                      </button>
                    </div>
                    <button data-df-ui="town" class="town-btn town-btn-sm" @click="showNpcTemplatePicker = false">
                      <TownIcon name="close" :size="12" />
                    </button>
                  </div>

                  <div v-if="npcTplTab === 'builtin'" class="chip-wrap">
                    <button
                      data-df-ui="town"
                      class="cast-tpl-chip"
                      :class="{ active: npcTplWorldFilter === 'all' }"
                      @click="npcTplWorldFilter = 'all'"
                    >
                      {{ store.copy.v4.castTplAllWorlds }}
                    </button>
                    <button
                      v-for="th in store.themes"
                      :key="th.id"
                      data-df-ui="town"
                      class="cast-tpl-chip"
                      :class="{ active: npcTplWorldFilter === th.id }"
                      @click="npcTplWorldFilter = th.id"
                    >
                      {{ store.locale === 'en' ? (th.name_en || th.name) : th.name }}
                    </button>
                    <button
                      data-df-ui="town"
                      class="cast-tpl-chip"
                      :class="{ active: npcTplWorldFilter === 'universal' }"
                      @click="npcTplWorldFilter = 'universal'"
                    >
                      {{ store.copy.v4.wizardTemplateUniversalTab }}
                    </button>
                  </div>

                  <input
                    v-model="npcTplQuery"
                    type="text"
                    class="df-picker-search"
                    :placeholder="store.copy.v4.castTplSearchPlaceholder"
                  />

                  <template v-if="npcTplTab === 'builtin'">
                    <p v-if="filteredBuiltinTemplates.length === 0" class="muted-note">
                      {{ store.copy.v4.castDfNoMatch }}
                    </p>
                    <div v-else class="cast-tpl-grid">
                      <button
                        v-for="(tpl, idx) in filteredBuiltinTemplates"
                        :key="`${tpl.worldId}-${tpl.id}-${idx}`"
                        data-df-ui="town"
                        class="cast-tpl-card"
                        @click="applyBuiltinTemplate(tpl)"
                      >
                        <img v-if="tpl.avatarUrl" :src="tpl.avatarUrl" :alt="tpl.name" class="df-card-ava" />
                        <span v-else class="df-card-ava fallback">{{ tpl.name.slice(0, 1) }}</span>
                        <div class="df-card-meta">
                          <strong>{{ tpl.name }}</strong>
                          <small>{{ tpl.roleTitle }} · {{ tpl.worldName }}</small>
                        </div>
                      </button>
                    </div>
                  </template>

                  <template v-else>
                    <p v-if="store.dfCharacters.length === 0" class="muted-note">
                      {{ store.copy.v4.castDfEmptyHint }}
                    </p>
                    <p v-else-if="filteredTplDfCards.length === 0" class="muted-note">
                      {{ store.copy.v4.castDfNoMatch }}
                    </p>
                    <div v-else class="cast-tpl-grid">
                      <button
                        v-for="card in filteredTplDfCards"
                        :key="card.id"
                        data-df-ui="town"
                        class="cast-tpl-card"
                        @click="applyDfCardToEditingNpc(card)"
                      >
                        <img v-if="card.avatarUrl" :src="card.avatarUrl" :alt="card.name" class="df-card-ava" />
                        <PortraitImage
                          v-else-if="card.portrait"
                          :portrait="(card.portrait as CharacterPortrait)"
                          :name="card.name"
                          :size="36"
                          class="df-card-ava-comp"
                        />
                        <span v-else class="df-card-ava fallback">{{ card.name.slice(0, 1) }}</span>
                        <div class="df-card-meta">
                          <strong>{{ card.name }}</strong>
                          <small>{{ card.roleTitle || card.summary || 'DiceFrame' }}</small>
                        </div>
                      </button>
                    </div>
                  </template>
                </div>

                <div class="cast-avatar-bar">
                  <img v-if="editingNpc.avatarUrl" :src="withSpriteCacheBust(editingNpc.avatarUrl)" :alt="editingNpc.name" class="cast-ava-lg" />
                  <div v-else class="cast-ava-lg fallback">{{ editingNpc.name.slice(0, 1) }}</div>
                  <button
                    type="button"
                    class="cast-walk-btn"
                    :title="store.copy.v4.skinGalleryTitle"
                    @click="openSkinGallery('npc')"
                  >
                    <canvas ref="npcCanvas" width="84" height="92" class="cast-walk-canvas" />
                  </button>
                  <div class="cast-upload-grid">
                    <label class="town-btn town-btn-sm town-btn-brass">
                      <span>{{ store.copy.v4.customUploadPortraitBtn }}</span>
                      <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingNpcPortrait" @change="handleNpcPortraitUpload" />
                    </label>
                    <button
                      data-df-ui="town"
                      class="town-btn town-btn-sm town-btn-brass"
                      :disabled="generatingArt"
                      @click="handleAiGenNpcPortrait"
                    >
                      <TownIcon name="sparkles" :size="11" />
                      <span>{{ generatingArt ? '...' : store.copy.v4.aiGenPortraitBtn }}</span>
                    </button>
                    <label class="town-btn town-btn-sm town-btn-indigo">
                      <span>{{ store.copy.v4.customUploadSpriteBtn }}</span>
                      <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingNpcSprite" @change="handleNpcSpriteUpload" />
                    </label>
                    <button
                      data-df-ui="town"
                      class="town-btn town-btn-sm town-btn-indigo"
                      :disabled="generatingArt"
                      @click="handleAiGenNpcSprite21"
                    >
                      <TownIcon name="sparkles" :size="11" />
                      <span>{{ generatingArt ? '...' : store.copy.v4.aiGenSprite21Btn }}</span>
                    </button>
                    <button
                      data-df-ui="town"
                      class="town-btn town-btn-sm"
                      @click="copyNpcSprite21Prompt"
                    >
                      <span>{{ store.copy.v4.copySpritePromptBtn }}</span>
                    </button>
                    <a
                      href="/v2-assets/town-assets/worlds/templates/reference-21frame.png"
                      download="diceframe-21frame-template.png"
                      class="town-btn town-btn-sm"
                    >
                      <span>{{ store.copy.v4.downloadTemplate21Btn }}</span>
                    </a>
                  </div>
                </div>

                <label class="strip-field">
                  <span>{{ store.copy.v4.artExtraPromptLabel }}</span>
                  <input
                    v-model="activeNpcArtExtra"
                    type="text"
                    class="art-extra-input"
                    :placeholder="store.copy.v4.artExtraPromptPlaceholder"
                  />
                </label>

                <div class="strip-field">
                  <span>{{ store.copy.v4.castSpriteLabel }}</span>
                  <div class="mini-skin-strip">
                    <button
                      v-for="w in orderedWardrobe"
                      :key="w.id"
                      data-df-ui="town"
                      class="mini-skin-btn"
                      :class="{ active: editingNpc.spriteSheetUrl === w.spriteSheetUrl }"
                      :title="w.label"
                      @click="editingNpc.spriteSheetUrl = w.spriteSheetUrl; editingNpc.avatarUrl = w.portraitUrl"
                    >
                      <img :src="w.portraitUrl" :alt="w.label" />
                    </button>
                  </div>
                </div>

                <div class="compact-strip">
                  <label class="strip-field">
                    <span>{{ store.copy.v4.castNameLabel }}</span>
                    <input v-model="editingNpc.name" type="text" />
                  </label>
                  <label class="strip-field">
                    <span>{{ store.copy.v4.castRoleLabel }}</span>
                    <input v-model="editingNpc.roleTitle" type="text" />
                  </label>
                </div>

                <label class="strip-field">
                  <span>{{ store.copy.v4.castPersonaLabel }}</span>
                  <textarea v-model="editingNpc.personality" rows="2" />
                </label>

                <label class="strip-field">
                  <span>{{ store.copy.v4.castGreetingLabel }}</span>
                  <input v-model="editingNpc.greeting" type="text" />
                </label>
              </div>
            </div>
          </div>

          <!-- BOOKMARK 3: Opening Scenario & Worldbook -->
          <div v-if="activeTab === 'story'" class="folio-stack">
            <!-- Section A: Opening Scenario -->
            <div class="story-scroll-card">
              <div class="story-card-head">
                <span class="block-label">{{ store.copy.v4.wizardScenarioSourceLabel }}</span>
                <div class="story-seg-bar">
                  <button
                    data-df-ui="town"
                    class="story-seg-btn"
                    :class="{ active: scenarioSource === 'builtin' }"
                    @click="scenarioSource = 'builtin'"
                  >
                    {{ store.copy.v4.wizardScenarioBuiltin }}
                  </button>
                  <button
                    data-df-ui="town"
                    class="story-seg-btn"
                    :class="{ active: scenarioSource === 'custom' }"
                    @click="scenarioSource = 'custom'"
                  >
                    {{ store.copy.v4.wizardScenarioCustom }}
                  </button>
                  <button
                    data-df-ui="town"
                    class="story-seg-btn"
                    :class="{ active: scenarioSource === 'df_adventure' }"
                    @click="scenarioSource = 'df_adventure'"
                  >
                    {{ store.copy.v4.wizardScenarioDfAdv }} ({{ store.dfAdventures.length }})
                  </button>
                </div>
              </div>

              <!-- Built-in Scenario with 1-Click Tweak -->
              <div v-if="scenarioSource === 'builtin'" class="story-preview-block">
                <div class="story-preview-top">
                  <strong>{{ activeThemeObj?.scenarioTitle || activeThemeObj?.name }}</strong>
                  <button data-df-ui="town" class="town-btn town-btn-sm" @click="tweakBuiltinScenario">
                    <TownIcon name="sliders" :size="11" />
                    <span>{{ store.copy.v4.wizardScenarioEditPresetBtn }}</span>
                  </button>
                </div>
                <p>{{ activeThemeObj?.scenarioHook || activeThemeObj?.subtitle }}</p>
              </div>

              <!-- Custom / AI-Generated Scenario -->
              <div v-if="scenarioSource === 'custom'" class="folio-stack">
                <div class="inline-row">
                  <input v-model="scenarioPrompt" type="text" :placeholder="store.copy.v4.wizardScenarioPromptPlaceholder" />
                  <button data-df-ui="town" class="town-btn town-btn-sm town-btn-indigo" :disabled="generatingScenario" @click="handleGenerateScenario">
                    <TownIcon name="sparkles" :size="12" />
                    <span>{{ generatingScenario ? '...' : store.copy.v4.wizardScenarioGenBtn }}</span>
                  </button>
                </div>
                <label class="strip-field">
                  <span>{{ store.copy.v4.wizardScenarioTitleLabel }}</span>
                  <input v-model="customScenarioTitle" type="text" />
                </label>
                <label class="strip-field">
                  <span>{{ store.copy.v4.wizardScenarioHookLabel }}</span>
                  <textarea v-model="customScenarioHook" rows="2" />
                </label>
                <div v-if="customScenarioPhases.length > 0" class="story-phases-row">
                  <span class="story-phases-label">{{ store.copy.v4.wizardScenarioPhasesLabel }}</span>
                  <div class="chip-wrap">
                    <span v-for="(ph, idx) in customScenarioPhases" :key="idx" class="story-phase-pill">
                      {{ idx + 1 }}. {{ ph }}
                    </span>
                  </div>
                </div>
              </div>

              <!-- DF Adventure Import -->
              <div v-if="scenarioSource === 'df_adventure'">
                <div v-if="store.dfAdventures.length === 0" class="muted-note">{{ store.copy.v4.wizardNoDfAdventures }}</div>
                <div v-else class="mode-triptych">
                  <button
                    v-for="adv in store.dfAdventures"
                    :key="adv.id"
                    data-df-ui="town"
                    class="rpg-tile"
                    :class="{ active: selectedAdventureId === adv.id }"
                    @click="selectedAdventureId = adv.id"
                  >
                    <strong>{{ adv.title }}</strong>
                    <small>{{ adv.summary || adv.ruleId }}</small>
                  </button>
                </div>
              </div>
            </div>

            <!-- Section B: Worldbook & Lore -->
            <div class="grimoire-box">
              <div class="lore-card-head">
                <div class="lore-head-copy">
                  <div class="lore-title-row">
                    <strong>{{ store.copy.v4.wizardLoreTitle }}</strong>
                    <span class="lore-summary-pill">
                      {{ store.copy.v4.wizardLoreSummary(customLoreEntries.length, selectedLorebooks.length) }}
                    </span>
                  </div>
                  <p class="muted-note">{{ store.copy.v4.wizardLoreSub }}</p>
                </div>
                <div class="lore-toolbar">
                  <button
                    data-df-ui="town"
                    class="town-btn town-btn-sm town-btn-indigo"
                    @click="toggleLoreDrawer('ai')"
                  >
                    <TownIcon name="sparkles" :size="12" />
                    <span>{{ store.copy.v4.wizardLoreAiBtn }}</span>
                  </button>
                  <button
                    data-df-ui="town"
                    class="town-btn town-btn-sm"
                    :class="{ 'town-btn-brass': activeLoreDrawer === 'manual' }"
                    @click="toggleLoreDrawer('manual')"
                  >
                    <TownIcon name="plus" :size="12" />
                    <span>{{ store.copy.v4.wizardLoreManualBtn }}</span>
                  </button>
                  <label class="town-btn town-btn-sm">
                    <span>{{ store.copy.v4.wizardLoreImportBtn }}</span>
                    <input type="file" accept=".txt,.md,.json" hidden @change="handleLoreFileUpload" />
                  </label>
                  <button
                    v-if="store.dfLorebooks.length > 0"
                    data-df-ui="town"
                    class="town-btn town-btn-sm"
                    :class="{ 'town-btn-brass': activeLoreDrawer === 'df' }"
                    @click="toggleLoreDrawer('df')"
                  >
                    <TownIcon name="book" :size="12" />
                    <span>{{ store.copy.v4.wizardLoreDfToggle }} ({{ store.dfLorebooks.length }})</span>
                  </button>
                </div>
              </div>

              <!-- Mutually Exclusive Add Drawers -->
              <div v-if="activeLoreDrawer === 'ai'" class="inline-row drawer-panel">
                <input v-model="loreAiTopic" type="text" :placeholder="store.copy.v4.wizardLoreAiTopicPlaceholder" />
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-indigo" :disabled="generatingLore" @click="handleGenerateLore">
                  <span>{{ generatingLore ? '...' : store.copy.v4.wizardLoreAiBtn }}</span>
                </button>
              </div>

              <div v-else-if="activeLoreDrawer === 'manual'" class="drawer-panel folio-stack">
                <div class="compact-strip">
                  <input v-model="loreTitle" type="text" :placeholder="store.copy.v4.wizardLoreEntryTitlePlaceholder" />
                  <input v-model="loreKeywords" type="text" :placeholder="store.copy.v4.wizardLoreEntryKwPlaceholder" />
                </div>
                <div class="inline-row">
                  <input v-model="loreBody" type="text" :placeholder="store.copy.v4.wizardLoreEntryBodyPlaceholder" />
                  <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="addManualLore">
                    <span>{{ store.copy.v4.wizardLoreAddEntryBtn }}</span>
                  </button>
                </div>
              </div>

              <div v-else-if="activeLoreDrawer === 'df' && store.dfLorebooks.length > 0" class="chip-wrap drawer-panel">
                <button
                  v-for="lb in store.dfLorebooks"
                  :key="lb.id"
                  data-df-ui="town"
                  class="town-btn town-btn-sm"
                  :class="{ 'town-btn-green': selectedLorebooks.includes(lb.id) }"
                  @click="toggleLorebook(lb.id)"
                >
                  <span>{{ lb.name }} ({{ lb.entryCount }})</span>
                </button>
              </div>

              <!-- Always-Visible Linked DF Lorebooks Chips -->
              <div v-if="selectedDfLorebookObjs.length > 0" class="linked-df-row">
                <span class="story-phases-label">{{ store.copy.v4.wizardLoreLinkedDfLabel }}</span>
                <div class="chip-wrap">
                  <button
                    v-for="lb in selectedDfLorebookObjs"
                    :key="lb.id"
                    data-df-ui="town"
                    class="linked-df-chip"
                    @click="toggleLorebook(lb.id)"
                  >
                    <span>{{ lb.name }} ({{ lb.entryCount }})</span>
                    <TownIcon name="close" :size="10" />
                  </button>
                </div>
              </div>

              <!-- Active Custom / AI / Imported Lore Entries -->
              <div v-if="customLoreEntries.length === 0 && selectedDfLorebookObjs.length === 0" class="muted-note">
                {{ store.copy.v4.wizardLoreEmpty }}
              </div>
              <div v-else-if="customLoreEntries.length > 0" class="lore-shelf">
                <div v-for="entry in customLoreEntries" :key="entry.id" class="lore-slip">
                  <div class="lore-slip-body">
                    <div class="lore-slip-head">
                      <strong>{{ entry.title }}</strong>
                      <span v-if="entry.keywords?.length" class="lore-kw-tag">{{ entry.keywords.slice(0, 3).join(' · ') }}</span>
                    </div>
                    <small>{{ entry.content.slice(0, 110) }}</small>
                  </div>
                  <button data-df-ui="town" class="town-btn town-btn-sm" @click="removeLore(entry.id)">
                    <TownIcon name="close" :size="11" />
                  </button>
                </div>
              </div>
            </div>
          </div>

          <!-- BOOKMARK 4: Real Fate Seed, Doom Clock & TRPG Rule Engine (NO fake biome map!) -->
          <div v-if="activeTab === 'rules'" class="folio-stack">
            <div class="section-block">
              <span class="block-label">{{ store.copy.v4.scenarioKindLabel }}</span>
              <div class="mode-triptych">
                <button
                  v-for="sk in scenarioKinds"
                  :key="sk"
                  data-df-ui="town"
                  class="rpg-tile"
                  :class="{ active: scenarioKind === sk }"
                  @click="scenarioKind = sk; if (sk !== 'mystery') doomTicks = 0; if (sk === 'slice_of_life') storyteller = 'peaceful'"
                >
                  <strong>{{ store.copy.v4.scenarioKinds[sk].title }}</strong>
                  <small>{{ store.copy.v4.scenarioKinds[sk].desc }}</small>
                </button>
              </div>
            </div>

            <div v-if="scenarioKind === 'mystery'" class="story-scroll-card">
              <strong>{{ store.copy.v4.fateSeedExplainTitle }}</strong>
              <p>{{ store.copy.v4.fateSeedExplainBody }}</p>
            </div>

            <div class="section-block">
              <span class="block-label">{{ store.copy.v4.storytellerLabel }}</span>
              <div class="mode-triptych">
                <button
                  v-for="st in storytellers"
                  :key="st"
                  data-df-ui="town"
                  class="rpg-tile"
                  :class="{ active: storyteller === st }"
                  @click="storyteller = st"
                >
                  <strong>{{ store.copy.v4.storytellers[st].title }}</strong>
                  <small>{{ store.copy.v4.storytellers[st].desc }}</small>
                </button>
              </div>
            </div>

            <div class="section-block">
              <span class="block-label">{{ store.copy.v4.wizardRuleSystemLabel }}</span>
              <div class="mode-triptych">
                <button
                  v-for="rs in ruleSystems"
                  :key="rs"
                  data-df-ui="town"
                  class="rpg-tile"
                  :class="{ active: ruleSystem === rs }"
                  @click="ruleSystem = rs"
                >
                  <strong>{{ store.copy.v4.wizardRuleSystems[rs].title }}</strong>
                  <small>{{ store.copy.v4.wizardRuleSystems[rs].desc }}</small>
                </button>
              </div>
            </div>

            <div v-if="scenarioKind === 'mystery'" class="section-block">
              <span class="block-label">{{ store.copy.v4.wizardDoomPaceLabel }}</span>
              <div class="chip-wrap">
                <button
                  v-for="pace in store.copy.v4.wizardDoomPaces"
                  :key="pace.ticks"
                  data-df-ui="town"
                  class="town-btn town-btn-sm"
                  :class="{ 'town-btn-brass': doomTicks === pace.ticks }"
                  @click="doomTicks = pace.ticks"
                >
                  {{ pace.label }}
                </button>
              </div>
            </div>

            <!-- Live Real World Manifest Summary -->
            <div class="summary-grid">
              <div class="summary-cell">
                <small>{{ store.copy.v4.worldSummaryMapLabel }}</small>
                <strong>{{ activeThemeObj?.name }} · {{ store.copy.v4.hd2dTopologies[hd2dTopology]?.label || hd2dTopology }}</strong>
              </div>
              <div class="summary-cell">
                <small>{{ store.copy.v4.worldSummaryCastLabel }}</small>
                <strong>{{ castList.length }}</strong>
              </div>
              <div class="summary-cell">
                <small>{{ store.copy.v4.worldSummaryLoreLabel }}</small>
                <strong>{{ customLoreEntries.length }} + DF({{ selectedLorebooks.length }})</strong>
              </div>
              <div class="summary-cell">
                <small>{{ store.copy.v4.worldSummaryAtmosLabel }}</small>
                <strong>{{ activeAtmosphere.label }}</strong>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>

    <!-- Visual All-Skins Gallery Modal (Hover-to-Walk Live 21-Frame Picker) -->
    <div
      v-if="skinGalleryOpen"
      class="skin-gallery-backdrop"
      @click.self="skinGalleryOpen = false"
    >
      <div class="tw-card skin-gallery-modal">
        <header class="skin-gallery-head">
          <div>
            <h4>{{ store.copy.v4.skinGalleryTitle }}</h4>
            <p>{{ store.copy.v4.skinGallerySub }}</p>
          </div>
          <button data-df-ui="town" class="town-btn town-btn-sm" @click="skinGalleryOpen = false">
            <TownIcon name="close" :size="14" />
          </button>
        </header>

        <div class="skin-gallery-filters">
          <button
            data-df-ui="town"
            class="cast-tpl-chip"
            :class="{ active: skinGalleryWorld === 'all' }"
            @click="skinGalleryWorld = 'all'"
          >
            {{ store.copy.v4.castTplAllWorlds }} ({{ orderedWardrobe.length }})
          </button>
          <button
            v-for="th in skinGalleryThemes"
            :key="th.id"
            data-df-ui="town"
            class="cast-tpl-chip"
            :class="{ active: skinGalleryWorld === th.id }"
            @click="skinGalleryWorld = th.id"
          >
            {{ store.locale === 'en' ? (th.name_en || th.name) : th.name }}
          </button>
          <button
            data-df-ui="town"
            class="cast-tpl-chip"
            :class="{ active: skinGalleryWorld === 'universal' }"
            @click="skinGalleryWorld = 'universal'"
          >
            {{ store.copy.v4.wizardTemplateUniversalTab }}
          </button>
        </div>

        <div class="skin-gallery-grid town-scroll">
          <button
            v-for="item in filteredWardrobeSkins"
            :key="item.id"
            type="button"
            data-df-ui="town"
            class="skin-gallery-card"
            :class="{
              active:
                (skinGalleryTarget === 'hero' ? selectedSkinUrl : editingNpc?.spriteSheetUrl) ===
                item.spriteSheetUrl,
            }"
            @click="selectWardrobeSkin(item)"
          >
            <img
              v-if="item.portraitUrl"
              :src="withSpriteCacheBust(item.portraitUrl)"
              :alt="item.label"
              class="skin-card-portrait-pip"
            />
            <span
              v-if="
                (skinGalleryTarget === 'hero' ? selectedSkinUrl : editingNpc?.spriteSheetUrl) ===
                item.spriteSheetUrl
              "
              class="skin-card-active-tag"
            >
              {{ store.copy.v4.skinGalleryActiveTag }}
            </span>
            <div class="skin-sprite-stage">
              <div
                class="skin-sprite-preview"
                :style="{ backgroundImage: `url(${withSpriteCacheBust(item.spriteSheetUrl)})` }"
              />
            </div>
            <strong>{{ store.locale === 'en' ? (item.labelEn || item.label) : item.label }}</strong>
            <small>
              {{ store.locale === 'en' ? (item.roleTitleEn || item.roleTitle) : item.roleTitle }}
              · {{ skinWorldDisplayName(item.worldId) }}
            </small>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.folio-book {
  width: min(1080px, 96vw);
  height: min(760px, 92vh);
  display: grid;
  grid-template-columns: 356px 1fr;
  overflow: hidden;
  padding: 0;
}

.folio-stage {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-height: 0;
  overflow: hidden;
  gap: 10px;
  padding: 14px;
  background: var(--tw-stage-bg);
  border-right: 1px solid var(--tw-brass-dim);
}

.stage-postcard {
  flex-shrink: 0;
  position: relative;
  border-radius: 14px;
  overflow: hidden;
  height: 152px;
  border: 1.5px solid var(--tw-brass-dim);
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.22);
}
.stage-postcard-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.stage-postcard-veil {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, rgba(10, 14, 22, 0.45) 0%, rgba(10, 14, 22, 0.12) 45%, rgba(10, 14, 22, 0.86) 100%);
}
.stage-postcard-top {
  position: absolute;
  top: 8px;
  left: 8px;
  right: 8px;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.stage-seal {
  padding: 3px 9px;
  border-radius: 99px;
  background: rgba(182, 132, 54, 0.94);
  color: #fffaf0;
  font-size: 11px;
  font-weight: 800;
}
.stage-seed-tag {
  padding: 3px 8px;
  border-radius: 7px;
  background: rgba(14, 19, 30, 0.8);
  color: #f7e6bf;
  font-size: 10.5px;
  font-weight: 700;
  font-family: monospace;
}
.stage-postcard-bottom {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: 9px;
}
.stage-postcard-bottom h2 {
  margin: 0;
  font-size: 19px;
  color: #fffaf0 !important;
  text-shadow: 0 2px 6px rgba(0, 0, 0, 0.72);
}
.stage-postcard-bottom p {
  margin: 2px 0 0;
  font-size: 11.5px;
  color: #f3e4c4 !important;
}

.stage-hero-box {
  flex: 1;
  min-height: 0;
  padding: 11px;
  border-radius: 14px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  gap: 10px;
  overflow-y: auto;
}
.hero-btn-stack {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
}
.hero-token-preview {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 114px;
  gap: 2px;
}
.token-medallion {
  width: 78px;
  height: 78px;
  border-radius: 50%;
  overflow: hidden;
  border: 3px solid var(--tw-brass);
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.35);
}
.token-medallion img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.token-pedestal {
  width: 58px;
  height: 12px;
  border-radius: 50%;
  background: linear-gradient(180deg, #b68436 0%, #5a3816 100%);
  border: 1px solid #f7da94;
}
.token-mode-check {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 700;
  color: var(--tw-parchment);
  cursor: pointer;
}
.advanced-sprite-box {
  border-radius: 9px;
  padding: 6px 8px;
  background: var(--tw-surface-2);
  border: 1px dashed var(--tw-brass-dim);
  font-size: 11px;
  color: var(--tw-parchment-muted);
}
.advanced-sprite-box summary {
  cursor: pointer;
  font-weight: 700;
  color: var(--tw-brass-bright);
}
.art-extra-input {
  width: 100%;
  margin-top: 6px;
  padding: 6px 9px !important;
  font-size: 11.5px !important;
}
.advanced-sprite-actions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
  margin-top: 8px;
}
.advanced-sprite-actions .town-btn {
  width: 100%;
  font-size: 11px;
  padding: 0 8px !important;
}
.wizard-forge-canvas {
  width: 100%;
  height: auto;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  cursor: crosshair;
  display: block;
}
.optional-tab {
  border-style: dashed !important;
}
.hero-top-flex {
  display: grid;
  grid-template-columns: 112px 1fr;
  gap: 8px;
  align-items: center;
}
.hero-portrait-col,
.hero-walk-col {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
}
.hero-portrait-img {
  width: 88px;
  height: 88px;
  border-radius: 12px;
  object-fit: cover;
  border: 2px solid var(--tw-brass-dim);
}
.hero-btn-stack {
  display: flex;
  flex-direction: column;
  gap: 5px;
  width: 100%;
}
.hero-btn-stack .town-btn {
  width: 100%;
}
.hero-upload-mini {
  width: 100%;
}
.hero-stage-row {
  display: flex;
  align-items: center;
  gap: 4px;
}
.hero-canvas {
  width: 116px;
  height: 114px;
}
.hero-arrow {
  width: 24px;
  height: 24px;
  padding: 0;
  border-radius: 99px;
}
.hero-name-row {
  display: grid;
  grid-template-columns: 1fr 94px;
  gap: 6px;
}
.hero-name-input,
.hero-origin-select {
  padding: 6px 8px !important;
  font-size: 12px !important;
}

.hero-pips-grid {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.pip-row {
  display: grid;
  grid-template-columns: 42px 1fr 22px;
  align-items: center;
  gap: 7px;
  font-size: 11.5px;
}
.pip-label {
  color: var(--tw-parchment-muted);
  font-weight: 700;
}
.pip-track {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 4px;
}
.pip-gem {
  height: 10px;
  border-radius: 4px;
  border: 1px solid var(--tw-brass-dim);
  background: transparent;
  cursor: pointer;
  padding: 0;
}
.pip-gem.filled {
  background: var(--tw-brass);
  border-color: var(--tw-brass-bright);
}
.pip-num {
  text-align: right;
  font-weight: 800;
  color: var(--tw-brass-bright);
}

.stage-cta-row {
  display: flex;
  gap: 8px;
}
.stage-go-btn {
  flex: 1;
  padding: 10px 14px;
  font-size: 13.5px;
}

.folio-pages {
  display: flex;
  flex-direction: column;
  padding: 15px 20px;
  gap: 11px;
  min-height: 0;
}
.folio-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.folio-title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.folio-title h3 {
  margin: 0;
  font-size: 18px;
}

.folio-bookmarks {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
}
.bookmark-tab {
  padding: 8px 10px;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment-muted);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.bookmark-tab.active {
  background: var(--tw-brass-faint);
  border-color: var(--tw-brass-bright);
  color: var(--tw-parchment);
  box-shadow: inset 0 -2px 0 var(--tw-brass);
}

.folio-scroll {
  flex: 1;
  overflow-y: auto;
  padding-right: 4px;
}
.folio-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.world-gallery {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.world-poster-btn {
  display: flex;
  flex-direction: column;
  padding: 0;
  overflow: hidden;
  border-radius: 12px;
  border: 2px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  text-align: left;
  cursor: pointer;
}
.world-poster-btn.active {
  border-color: var(--tw-brass-bright);
  box-shadow: 0 0 0 2px var(--tw-brass-faint);
}
.poster-thumb {
  width: 100%;
  height: 84px;
  object-fit: cover;
  display: block;
}
.poster-meta {
  padding: 7px 10px;
  display: flex;
  flex-direction: column;
}
.poster-meta strong {
  font-size: 13px;
}
.poster-meta small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
}

.custom-map-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.custom-map-badge {
  font-size: 11.5px;
  font-weight: 800;
  color: var(--tw-jade);
}

.mode-triptych {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 9px;
}
.rpg-tile {
  text-align: left;
  padding: 10px 11px;
  border-radius: 12px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.rpg-tile.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.rpg-tile small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
  line-height: 1.4;
}

.compact-strip {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.strip-field,
.section-block {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.strip-field > span,
.block-label {
  font-size: 12px;
  font-weight: 700;
  color: var(--tw-parchment-muted);
}
.inline-row {
  display: flex;
  gap: 8px;
}
.inline-row input {
  flex: 1;
}
.chip-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.style-swatch-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.style-swatch-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.style-swatch-btn.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.swatch-bars {
  display: inline-flex;
  gap: 2px;
}
.swatch-bars i {
  width: 7px;
  height: 12px;
  border-radius: 2px;
  display: block;
}

/* FULL CAST EDITOR */
.cast-toolbar {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.df-picker-box {
  padding: 11px 12px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.df-picker-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.df-picker-head strong {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--tw-brass-bright);
}
.df-picker-search {
  width: 100%;
  padding: 6px 10px !important;
  font-size: 12px !important;
}
.df-picker-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
  max-height: 196px;
  overflow-y: auto;
  padding-right: 2px;
}
.df-card-tile {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 8px;
  border-radius: 10px;
  background: var(--tw-surface-2);
  border: 1px solid var(--tw-brass-dim);
  min-width: 0;
}
.df-card-tile.added {
  border-color: rgba(52, 211, 153, 0.55);
}
.df-card-ava,
.df-card-ava-comp {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  object-fit: cover;
  flex-shrink: 0;
  overflow: hidden;
}
.df-card-ava.fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--tw-brass-faint);
  font-weight: 800;
  font-size: 14px;
  color: var(--tw-brass-bright);
}
.df-card-meta {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.df-card-meta strong {
  font-size: 12.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.df-card-meta small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cast-studio-split {
  display: grid;
  grid-template-columns: 204px 1fr;
  gap: 12px;
  align-items: start;
}
.cast-list-col {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 410px;
  overflow-y: auto;
}
.cast-roster-btn {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 7px 9px;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  text-align: left;
  cursor: pointer;
}
.cast-roster-btn.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.cast-ava-sm,
.cast-ava-fallback {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  object-fit: cover;
  flex-shrink: 0;
}
.cast-ava-fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--tw-brass-faint);
  font-weight: 800;
}
.cast-roster-meta {
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.cast-roster-meta strong {
  font-size: 12.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cast-roster-meta small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.cast-editor-card {
  padding: 13px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.cast-editor-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.cast-editor-head-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}
.cast-tpl-drawer {
  padding: 10px 11px;
  border-radius: 10px;
  background: var(--tw-surface-2);
  border: 1px dashed var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.cast-tpl-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.cast-tpl-chip {
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment-muted);
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}
.cast-tpl-chip.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
  color: var(--tw-brass-bright);
}
.cast-tpl-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  max-height: 176px;
  overflow-y: auto;
  padding-right: 2px;
}
.cast-tpl-card {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border-radius: 9px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  text-align: left;
  cursor: pointer;
  min-width: 0;
  transition: border-color 0.14s ease, background 0.14s ease;
}
.cast-tpl-card:hover {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.cast-avatar-bar {
  display: flex;
  align-items: center;
  gap: 10px;
}
.cast-ava-lg {
  width: 64px;
  height: 64px;
  border-radius: 12px;
  object-fit: cover;
  border: 2px solid var(--tw-brass-dim);
  flex-shrink: 0;
}
.cast-ava-lg.fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 24px;
  font-weight: 800;
  background: var(--tw-brass-faint);
}
.cast-walk-canvas {
  width: 76px;
  height: 84px;
  border-radius: 10px;
  background: radial-gradient(circle at 50% 45%, var(--tw-brass-faint), transparent 72%);
  border: 1px solid var(--tw-brass-dim);
  image-rendering: pixelated;
  flex-shrink: 0;
}
.cast-upload-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
  flex: 1;
  min-width: 0;
}
.cast-upload-grid .town-btn {
  width: 100%;
  padding: 0 8px !important;
  font-size: 11px;
}
.cast-template-link {
  grid-column: 1 / -1;
}
.mini-skin-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.mini-skin-btn {
  padding: 2px;
  border-radius: 8px;
  border: 1.5px solid var(--tw-brass-dim);
  background: transparent;
  cursor: pointer;
}
.mini-skin-btn.active {
  border-color: var(--tw-brass-bright);
  box-shadow: 0 0 0 2px var(--tw-brass-faint);
}
.mini-skin-btn img {
  width: 34px;
  height: 34px;
  border-radius: 6px;
  object-fit: cover;
  display: block;
}

.story-scroll-card,
.grimoire-box {
  padding: 13px 15px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.story-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.story-seg-bar {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 3px;
  border-radius: 10px;
  background: var(--tw-surface-2);
  border: 1px solid var(--tw-brass-dim);
}
.story-seg-btn {
  height: 26px;
  padding: 0 10px;
  border-radius: 7px;
  border: none;
  background: transparent;
  color: var(--tw-parchment-muted);
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.14s ease, color 0.14s ease;
}
.story-seg-btn.active {
  background: var(--tw-brass-faint);
  color: var(--tw-brass-bright);
  box-shadow: inset 0 0 0 1px var(--tw-brass-dim);
}
.story-preview-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.story-preview-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.story-phases-row,
.linked-df-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.story-phases-label {
  font-size: 11px;
  font-weight: 700;
  color: var(--tw-parchment-muted);
}
.story-phase-pill {
  padding: 3px 9px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
  font-size: 11px;
  font-weight: 700;
}
.lore-card-head {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.lore-head-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.lore-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.lore-summary-pill {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
}
.lore-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.linked-df-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 26px;
  padding: 0 9px;
  border-radius: 99px;
  border: 1px solid rgba(52, 211, 153, 0.45);
  background: rgba(16, 91, 67, 0.24);
  color: var(--tw-parchment);
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
}
.lore-slip-body {
  min-width: 0;
  flex: 1;
}
.lore-slip-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.lore-kw-tag {
  font-size: 10.5px;
  color: var(--tw-brass-bright);
  opacity: 0.9;
}
.story-scroll-card p,
.muted-note {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--tw-parchment-muted);
}
.drawer-panel {
  padding: 10px;
  border-radius: 10px;
  background: var(--tw-brass-faint);
  border: 1px dashed var(--tw-brass-dim);
}
.lore-shelf {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 160px;
  overflow-y: auto;
}
.lore-slip {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border-radius: 9px;
  background: var(--tw-brass-faint);
  font-size: 12px;
}
.lore-slip small {
  display: block;
  color: var(--tw-parchment-muted);
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 10px;
}
.summary-cell {
  padding: 11px 13px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.summary-cell small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
}
.summary-cell strong {
  font-size: 14px;
}

.hero-browse-skins-btn {
  margin-top: 4px;
  align-self: center;
  padding: 4px 10px;
  font-size: 11.5px;
}

.cast-walk-btn {
  padding: 0;
  border: 1px solid transparent;
  background: transparent;
  border-radius: 10px;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease;
}

.cast-walk-btn:hover {
  border-color: var(--tw-brass);
  background: rgba(212, 166, 86, 0.1);
}

.skin-gallery-backdrop {
  position: fixed;
  inset: 0;
  z-index: 60;
  background: rgba(8, 11, 18, 0.72);
  backdrop-filter: blur(4px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}

.skin-gallery-modal {
  width: min(880px, 94vw);
  max-height: 86vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 0;
}

.skin-gallery-head {
  flex-shrink: 0;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 18px 10px;
  border-bottom: 1px solid var(--tw-border-soft);
}

.skin-gallery-head h4 {
  margin: 0;
  font-size: 16px;
  color: var(--tw-parchment);
}

.skin-gallery-head p {
  margin: 3px 0 0;
  font-size: 12px;
  color: var(--tw-parchment-muted);
}

.skin-gallery-filters {
  flex-shrink: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 18px;
  border-bottom: 1px solid var(--tw-border-soft);
}

.skin-gallery-grid {
  flex: 1 1 auto;
  min-height: 0;
  padding: 14px 18px 20px;
  overflow-y: auto;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(144px, 1fr));
  grid-auto-rows: max-content;
  align-content: start;
  gap: 12px;
}

.skin-gallery-card {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  gap: 5px;
  height: auto;
  min-height: 156px;
  padding: 12px 10px 12px;
  border-radius: 12px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  cursor: pointer;
  text-align: center;
  transition: transform 0.12s ease, border-color 0.15s ease, background 0.15s ease;
}

.skin-gallery-card:hover {
  transform: translateY(-2px);
  border-color: var(--tw-brass);
  background: rgba(212, 166, 86, 0.12);
}

.skin-gallery-card.active {
  border-color: var(--tw-brass);
  background: rgba(212, 166, 86, 0.18);
  box-shadow: 0 0 0 1px var(--tw-brass);
}

.skin-card-portrait-pip {
  position: absolute;
  top: 6px;
  left: 6px;
  width: 28px;
  height: 28px;
  border-radius: 7px;
  object-fit: cover;
  border: 1px solid var(--tw-brass-dim);
  background: rgba(12, 16, 26, 0.7);
}

.skin-card-active-tag {
  position: absolute;
  top: 6px;
  right: 6px;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 700;
  background: var(--tw-brass);
  color: #1a1207;
}

.skin-sprite-stage {
  flex-shrink: 0;
  width: 68px;
  height: 82px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-top: 6px;
  overflow: hidden;
}

.skin-sprite-preview {
  width: 68px;
  height: 82px;
  background-repeat: no-repeat;
  background-size: 409.6px 409.6px;
  background-position: 0px -244.8px;
  image-rendering: pixelated;
}

.skin-gallery-card:hover .skin-sprite-preview {
  background-position-y: -81.6px;
  animation: skinWalkDown 0.72s steps(6) infinite;
}

@keyframes skinWalkDown {
  from {
    background-position-x: 0px;
  }
  to {
    background-position-x: -408px;
  }
}

.skin-gallery-card strong {
  display: block;
  flex-shrink: 0;
  font-size: 13px;
  line-height: 1.4;
  width: 100%;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.skin-gallery-card small {
  display: block;
  flex-shrink: 0;
  font-size: 11px;
  line-height: 1.35;
  color: var(--tw-parchment-muted);
  width: 100%;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

@media (max-width: 880px) {
  .folio-book {
    grid-template-columns: 1fr;
    height: 92vh;
    overflow-y: auto;
  }
  .cast-studio-split,
  .mode-triptych,
  .world-gallery,
  .compact-strip {
    grid-template-columns: 1fr;
  }
}
</style>
