import { computed } from 'vue'
import { generateCastEnsembleOnServer, generateNpcOnServer } from '../api'
import { townSound } from '../sound'
import type { DfCharacterCardPreview, TownCastDraft } from '../types'
import { filterDfCardsByQuery, resolveDfCardAvatarUrl } from './wizardHelpers'
import type { WizardState } from './useWizardState'

export interface BuiltinTemplateEntry extends TownCastDraft {
  worldId: string
  worldName: string
}

export function useWizardCast(
  state: WizardState,
  deps: {
    loadNpcSprite: (url?: string) => void
    copySprite21Prompt: (customLabel?: string, extraNote?: string) => Promise<void>
  },
) {
  const {
    store,
    themeId,
    seed,
    origin,
    castList,
    editingNpcId,
    editingNpc,
    generatingNpc,
    uploadingNpcPortrait,
    uploadingNpcSprite,
    dfCardQuery,
    showNpcTemplatePicker,
    npcTplWorldFilter,
    npcTplQuery,
    generatingArt,
    artStylePreset,
    artStyleCustomPrompt,
    activeNpcArtExtra,
    orderedWardrobe,
  } = state
  const { loadNpcSprite, copySprite21Prompt } = deps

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

  const filteredTplDfCards = computed(() => filterDfCardsByQuery(store.dfCharacters, npcTplQuery.value))

  const filteredDfCards = computed(() => filterDfCardsByQuery(store.dfCharacters, dfCardQuery.value))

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

  function copyNpcSprite21Prompt() {
    if (!editingNpc.value) return
    const desc = [editingNpc.value.name, editingNpc.value.roleTitle].filter(Boolean).join(', ')
    void copySprite21Prompt(desc, activeNpcArtExtra.value)
  }

  function loadDefaultCastForTheme(tid: string) {
    const th = store.themes.find((t) => t.id === tid)
    const raw = th?.defaultCast ?? []
    castList.value = raw.map((c) => ({ ...c }))
    editingNpcId.value = castList.value[0]?.id ?? ''
  }

  function isDfCardInCast(cardId: string): boolean {
    return castList.value.some((npc) => npc.sourceCardId === cardId)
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

  return {
    allBuiltinTemplates,
    filteredBuiltinTemplates,
    filteredTplDfCards,
    filteredDfCards,
    applyBuiltinTemplate,
    applyDfCardToEditingNpc,
    addBlankNpc,
    handleForgeCastEnsemble,
    handleAiGenerateNpc,
    removeNpcFromCast,
    clearAllCast,
    handleNpcPortraitUpload,
    handleNpcSpriteUpload,
    handleAiGenNpcPortrait,
    handleAiGenNpcSprite21,
    copyNpcSprite21Prompt,
    loadDefaultCastForTheme,
    isDfCardInCast,
    importDfCardIntoCast,
  }
}
