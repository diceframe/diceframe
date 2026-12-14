<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  Check,
  CheckSquare,
  Dices,
  Download,
  Edit3,
  ImagePlus,
  LayoutGrid,
  List,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Upload,
  User,
  X,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import LocalCardVaultPanel from './LocalCardVaultPanel.vue'
import PortraitPickerModal from './PortraitPickerModal.vue'
import { catalogApi, charactersApi, gamesApi, generationApi } from '@/api/endpoints'
import { discoverRuleBuilder, finalizeAuthoritativeCharacter, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { errorMessage, getCurrentGameKey } from '@/api/client'
import { fileToBase64 } from '@/api/sceneImages'
import type { CharacterCard, CharacterPortrait, PlayerSeat, RuleSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { localizeAttrKey, resolveRuleTitle, resolveRuleTitleById } from '@/lib/ruleDisplay'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const { locale, t } = useAppLocale()
const toast = useToastStore()

const activeTab = ref<'library' | 'current' | 'vault'>('library')
const viewMode = ref<'grid' | 'list'>('grid')
const search = ref('')
const ruleFilter = ref('')
const sortBy = ref<'recent' | 'name' | 'level'>('recent')

const cards = ref<CharacterCard[]>([])
const rules = ref<RuleSummary[]>([])
const currentPlayers = ref<PlayerSeat[]>([])
const currentNpcs = ref<Array<Record<string, unknown>>>([])
const proposals = ref<Array<Record<string, unknown>>>([])
const loading = ref(false)

// Batch mode
const batchMode = ref(false)
const selectedIds = ref<string[]>([])

// 4-step Character Editor Wizard Modal
const editing = ref<CharacterCard | null>(null)
const editStep = ref<1 | 2 | 3 | 4>(1)
const saving = ref(false)
const rollingAbilities = ref(false)
const rolledScores = ref<number[]>([])
const customAttrs = ref<Array<{ key: string; value: number }>>([])
const customSkills = ref<Array<{ name: string; value: number }>>([])
const customGold = ref(0)
const customEquipment = ref('')
const customInventory = ref('')
const editingPortrait = ref<CharacterPortrait | null>(null)
const portraitPickerOpen = ref(false)
const quickPortraitCard = ref<CharacterCard | null>(null)
const cardAdvPreview = ref<Record<string, unknown> | null>(null)
const cardAdvBusy = ref(false)
const builderDiscovery = ref<RuleBuilderDiscovery>({ supported: false, quickPresets: [], genericChoices: null })
const selectedPresetId = ref('')

function openQuickPortrait(c: CharacterCard) {
  quickPortraitCard.value = c
  portraitPickerOpen.value = true
}

async function onPortraitSelected(portrait: CharacterPortrait | null) {
  if (quickPortraitCard.value) {
    const target = quickPortraitCard.value
    quickPortraitCard.value = null
    const id = cardId(target)
    if (!id) return
    try {
      const isAuth = Boolean((target as unknown as Record<string, unknown>).ruleset_character)
      if (isAuth) {
        await charactersApi.updateCardProfile(id, { portrait })
      } else {
        await charactersApi.updateCard(id, { portrait })
      }
      toast.success(t('characterSaved'))
      await loadAll()
    } catch (err) {
      toast.error(errorMessage(err))
    }
    return
  }
  editingPortrait.value = portrait
}

const editingIsAuthoritative = computed(() =>
  Boolean(editing.value && cardId(editing.value) && (editing.value as unknown as Record<string, unknown>).ruleset_character),
)

const editingAuthoritativeSummary = computed(() => {
  if (!editingIsAuthoritative.value || !editing.value) return null
  const rc = (editing.value as unknown as Record<string, unknown>).ruleset_character as Record<string, unknown>
  const res = (rc.resources && typeof rc.resources === 'object' ? rc.resources : {}) as Record<string, unknown>
  const attrs = (rc.abilities && typeof rc.abilities === 'object' ? rc.abilities : rc.attributes || {}) as Record<string, unknown>
  return {
    level: Number(rc.level ?? editing.value.level ?? 1),
    hp: res.hp,
    maxHp: res.max_hp,
    ac: res.armor_class ?? res.ac,
    attrs: Object.entries(attrs).map(([k, v]) => ({ key: localizeAttrKey(k, t), val: Number(v) })).filter(x => Number.isFinite(x.val)),
  }
})

async function previewCardAdvancement() {
  if (!editing.value || !cardId(editing.value) || cardAdvBusy.value) return
  cardAdvBusy.value = true
  try {
    cardAdvPreview.value = await charactersApi.cardAdvancementPreview(cardId(editing.value), {})
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    cardAdvBusy.value = false
  }
}

async function applyCardAdvancement() {
  if (!editing.value || !cardId(editing.value) || !cardAdvPreview.value || cardAdvBusy.value) return
  cardAdvBusy.value = true
  try {
    await charactersApi.cardAdvancementApply(cardId(editing.value), {
      choices: {},
      expected_revision: Number(cardAdvPreview.value.revision ?? cardAdvPreview.value.expected_revision ?? 0),
    })
    toast.success(t('applyLevelUp'))
    cardAdvPreview.value = null
    editing.value = null
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    cardAdvBusy.value = false
  }
}

async function refreshBuilderForRule(ruleId: string) {
  builderDiscovery.value = await discoverRuleBuilder(ruleId, locale.value)
  if (builderDiscovery.value.quickPresets.length) {
    if (!builderDiscovery.value.quickPresets.some(p => p.id === selectedPresetId.value)) {
      selectedPresetId.value = builderDiscovery.value.quickPresets[0].id
    }
  } else {
    selectedPresetId.value = ''
  }
}

watch(
  () => editing.value?.rule_id,
  (rid) => {
    if (rid && editing.value && !cardId(editing.value)) {
      void refreshBuilderForRule(String(rid))
    }
  },
)

// SillyTavern / JSON Import Modal
const importModalOpen = ref(false)
const importFile = ref<File | null>(null)
const importTarget = ref<'shared' | 'npc'>('shared')
const importEmbeddedLore = ref(true)
const importing = ref(false)

// AI Generate Modal
const aiModalOpen = ref(false)
const aiPrompt = ref('')
const aiBusy = ref(false)

const gameKey = computed(() => String(route.query.game || getCurrentGameKey() || ''))

function cardId(c: CharacterCard): string {
  return String(c.card_id || c.id || '')
}

function cardTopStats(c: CharacterCard): Array<{ label: string; value: number }> {
  const sheet = ((c as unknown as Record<string, unknown>).character_sheet || {}) as Record<string, unknown>
  const attrs = (sheet.attributes || (c as unknown as Record<string, unknown>).attributes || {}) as Record<string, unknown>
  return Object.entries(attrs)
    .map(([k, v]) => ({ label: localizeAttrKey(k, t), value: Number(v) }))
    .filter(item => Number.isFinite(item.value))
    .sort((a, b) => b.value - a.value)
    .slice(0, 3)
}

const filteredCards = computed(() => {
  const q = search.value.trim().toLowerCase()
  let list = cards.value.filter(c => {
    if (ruleFilter.value && c.rule_id !== ruleFilter.value) return false
    if (!q) return true
    return `${c.character_name} ${c.race || ''} ${c.class || ''} ${c.rule_id || ''} ${c.background || ''}`.toLowerCase().includes(q)
  })
  if (sortBy.value === 'name') {
    list = [...list].sort((a, b) => (a.character_name || '').localeCompare(b.character_name || ''))
  } else if (sortBy.value === 'level') {
    list = [...list].sort((a, b) => Number(b.card_preview?.level || b.level || 1) - Number(a.card_preview?.level || a.level || 1))
  }
  return list
})

async function loadAll() {
  loading.value = true
  try {
    const [cRes, rRes] = await Promise.all([charactersApi.listCards(), catalogApi.rules()])
    cards.value = cRes.cards || []
    rules.value = rRes.rules || []
    if (gameKey.value) {
      const [chRes, propRes] = await Promise.allSettled([
        gamesApi.characters(gameKey.value),
        gamesApi.sheetProposals(gameKey.value),
      ])
      if (chRes.status === 'fulfilled') {
        currentPlayers.value = chRes.value.players || []
        currentNpcs.value = chRes.value.npcs || []
      }
      if (propRes.status === 'fulfilled') {
        proposals.value = propRes.value.proposals || []
      }
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

function toggleSelect(id: string) {
  if (selectedIds.value.includes(id)) selectedIds.value = selectedIds.value.filter(x => x !== id)
  else selectedIds.value = [...selectedIds.value, id]
}

async function batchExportSelected() {
  if (!selectedIds.value.length) return
  try {
    const res = await charactersApi.exportCards(selectedIds.value)
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `diceframe-cards-${selectedIds.value.length}.json`
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function batchDeleteSelected() {
  if (!selectedIds.value.length) return
  const ok = await toast.confirm({ title: t('deleteSelected'), content: `${selectedIds.value.length}`, danger: true })
  if (!ok) return
  for (const id of selectedIds.value) {
    await charactersApi.deleteCard(id).catch(() => null)
  }
  selectedIds.value = []
  batchMode.value = false
  toast.success(t('deleted'))
  await loadAll()
}

function openCreate() {
  editStep.value = 1
  rolledScores.value = []
  customAttrs.value = []
  customSkills.value = []
  customGold.value = 0
  customEquipment.value = ''
  customInventory.value = ''
  editingPortrait.value = null
  editing.value = {
    character_name: '',
    rule_id: rules.value[0]?.rule_id || '',
    race: '',
    class: '',
    background: '',
  }
  if (editing.value.rule_id) void refreshBuilderForRule(editing.value.rule_id)
}

function openEdit(c: CharacterCard) {
  editStep.value = 1
  rolledScores.value = []
  const sheet = ((c as unknown as Record<string, unknown>).character_sheet || {}) as Record<string, unknown>
  const attrs = (sheet.attributes || {}) as Record<string, unknown>
  customAttrs.value = Object.entries(attrs).map(([key, val]) => ({ key, value: Number(val) || 0 }))
  const rawSkills = Array.isArray(sheet.skills) ? sheet.skills : []
  customSkills.value = rawSkills.map(s =>
    typeof s === 'string'
      ? { name: s, value: 0 }
      : { name: String((s as Record<string, unknown>).name || ''), value: Number((s as Record<string, unknown>).value || 0) },
  )
  customGold.value = Number((sheet.currency as Record<string, unknown> | undefined)?.amount ?? sheet.gold ?? 0)
  customEquipment.value = Array.isArray(sheet.equipment)
    ? sheet.equipment.map(x => String((x as Record<string, unknown>).name || x)).join(', ')
    : ''
  customInventory.value = Array.isArray(sheet.inventory)
    ? sheet.inventory.map(x => String((x as Record<string, unknown>).name || x)).join(', ')
    : ''
  editingPortrait.value = (c.portrait || sheet.portrait || null) as CharacterPortrait | null
  editing.value = { ...c }
}

async function rollAbilitiesForRule() {
  if (!editing.value) return
  const ruleId = editing.value.rule_id || rules.value[0]?.rule_id || ''
  if (!ruleId) return
  rollingAbilities.value = true
  try {
    const res = await charactersApi.builderRollAbilities(ruleId)
    const vals = Array.isArray(res.values) ? res.values.map(Number) : []
    rolledScores.value = vals
    if (vals.length && !customAttrs.value.length) {
      let keys: string[] = []
      try {
        const ch = await charactersApi.builderChoices(ruleId, { character_name: editing.value.character_name || '' })
        const rawKeys = (ch.ability_keys || ch.attribute_keys || ch.abilities || []) as unknown[]
        if (Array.isArray(rawKeys)) {
          keys = rawKeys.map(k => (typeof k === 'string' ? k : String((k as Record<string, unknown>).id || (k as Record<string, unknown>).key || ''))).filter(Boolean)
        }
      } catch { /* ignore */ }
      customAttrs.value = vals.map((v, i) => ({ key: keys[i] || `STAT_${i + 1}`, value: v }))
    } else if (vals.length) {
      customAttrs.value = customAttrs.value.map((a, i) => ({ key: a.key, value: vals[i] ?? a.value }))
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    rollingAbilities.value = false
  }
}

async function saveCard() {
  if (!editing.value || !editing.value.character_name.trim()) return
  saving.value = true
  try {
    const id = cardId(editing.value)
    const attributes: Record<string, number> = {}
    for (const row of customAttrs.value) {
      if (row.key.trim()) attributes[row.key.trim()] = Number(row.value) || 0
    }
    const skills = customSkills.value.filter(s => s.name.trim()).map(s => ({ name: s.name.trim(), value: s.value }))
    const equipment = customEquipment.value.split(/[,，]/).map(s => s.trim()).filter(Boolean).map(name => ({ name }))
    const inventory = customInventory.value.split(/[,，]/).map(s => s.trim()).filter(Boolean).map(name => ({ name, qty: 1 }))

    const basePayload: Record<string, unknown> = {
      character_name: editing.value.character_name.trim(),
      race: editing.value.race || '',
      class: editing.value.class || '',
      background: editing.value.background || '',
      gold: customGold.value,
      portrait: editingPortrait.value,
      ...(Object.keys(attributes).length ? { attributes } : {}),
      ...(skills.length ? { skills } : {}),
      ...(equipment.length ? { equipment } : {}),
      ...(inventory.length ? { inventory } : {}),
    }
    if (id) {
      const isAuthoritative = Boolean((editing.value as unknown as Record<string, unknown>).ruleset_character)
      if (isAuthoritative) {
        await charactersApi.updateCardProfile(id, {
          character_name: editing.value.character_name.trim(),
          ...(editingPortrait.value ? { portrait: editingPortrait.value } : {}),
        })
      } else {
        await charactersApi.updateCard(id, basePayload)
      }
    } else {
      const targetRuleId = editing.value.rule_id || rules.value[0]?.rule_id || ''
      let createPayload: Record<string, unknown> = {
        ...basePayload,
        rule_id: targetRuleId,
      }
      const disc = await discoverRuleBuilder(targetRuleId, locale.value)
      if (disc.supported) {
        const finalized = await finalizeAuthoritativeCharacter(targetRuleId, disc, {
          presetId: selectedPresetId.value || undefined,
          name: editing.value.character_name.trim(),
          background: editing.value.background || '',
          portrait: editingPortrait.value,
          language: locale.value,
        })
        if (finalized) {
          createPayload = {
            ...finalized,
            rule_id: targetRuleId,
            character_name: editing.value.character_name.trim(),
            ...(editing.value.background?.trim() ? { background: editing.value.background.trim() } : {}),
            ...(editingPortrait.value ? { portrait: editingPortrait.value } : {}),
          }
        }
      }
      await charactersApi.createCard(createPayload)
    }
    editing.value = null
    toast.success(t('characterSaved'))
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

async function deleteCard(c: CharacterCard) {
  const ok = await toast.confirm({
    title: t('deleteCharacterCardTitle'),
    content: t('deleteCharacterCardContent', { name: c.character_name }),
    danger: true,
  })
  if (!ok) return
  try {
    await charactersApi.deleteCard(cardId(c))
    toast.success(t('deleted'))
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function exportCard(c: CharacterCard) {
  try {
    const res = await charactersApi.exportCards([cardId(c)])
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${c.character_name || 'character'}.json`
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function submitImportModal() {
  if (!importFile.value) return
  importing.value = true
  try {
    const fileData = await fileToBase64(importFile.value)
    await charactersApi.importCards({
      file_name: importFile.value.name,
      file_data: fileData,
      target: importTarget.value === 'npc' ? 'npc' : 'character_card',
      include_character_book: importEmbeddedLore.value,
      ...(gameKey.value && importTarget.value === 'npc' ? { game_key: gameKey.value } : {}),
    })
    importModalOpen.value = false
    importFile.value = null
    toast.success(t('importSuccess'))
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    importing.value = false
  }
}

async function resolveProposal(id: string, approved: boolean) {
  if (!gameKey.value) return
  try {
    await gamesApi.resolveSheetProposal(gameKey.value, id, approved)
    toast.success(approved ? t('approve') : t('reject'))
    await loadAll()
  } catch (err) { toast.error(errorMessage(err)) }
}

async function doAiGenerateCharacter() {
  if (!aiPrompt.value.trim()) return
  aiBusy.value = true
  try {
    const res = await generationApi.generateCharacter(aiPrompt.value.trim(), rules.value[0]?.rule_id || '')
    const ch = (res.character || {}) as Record<string, unknown>
    aiModalOpen.value = false
    aiPrompt.value = ''
    openCreate()
    if (editing.value) {
      editing.value.character_name = String(res.character_name || ch.character_name || ch.name || '')
      editing.value.rule_id = String(ch.rule_id || rules.value[0]?.rule_id || '')
      editing.value.race = String(ch.race || '')
      editing.value.class = String(ch.class || '')
      editing.value.background = String(ch.background || ch.description || '')
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    aiBusy.value = false
  }
}

onMounted(loadAll)
</script>

<template>
  <DfPageShell eyebrow="CHARACTER VAULT" :title="t('characterManagement')" :subtitle="t('charactersSubtitle')">
    <template #actions>
      <router-link to="/dnd5e-import">
        <DfButton size="sm" variant="outline"><Upload class="h-4 w-4" /><span>{{ t('dnd5eImportTitle') }}</span></DfButton>
      </router-link>
      <DfButton size="sm" variant="outline" @click="importModalOpen = true"><Upload class="h-4 w-4" /><span>{{ t('import') }}</span></DfButton>
      <DfButton size="sm" variant="accent-soft" @click="aiModalOpen = true"><Sparkles class="h-4 w-4" /><span>{{ t('aiGenerateCharacter') }}</span></DfButton>
      <DfButton size="sm" :loading="loading" @click="loadAll"><RefreshCw class="h-4 w-4" /><span>{{ t('refresh') }}</span></DfButton>
      <DfButton size="sm" variant="primary" @click="openCreate"><Plus class="h-4 w-4" /><span>{{ t('newCharacterCard') }}</span></DfButton>
    </template>

    <!-- 3 Tabs & Filter/Sort/Batch Toolbar -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="inline-flex items-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1">
        <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'library' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'library'">
          {{ t('sharedCharacterLibrary') }} ({{ cards.length }})
        </button>
        <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'current' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'current'">
          {{ t('currentGameCharacters') }} ({{ currentPlayers.length }})
        </button>
        <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'vault' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'vault'">
          {{ t('localCardVault') }}
        </button>
      </div>

      <div v-if="activeTab === 'library'" class="flex flex-wrap items-center gap-2">
        <div class="relative w-48 sm:w-56">
          <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input v-model="search" type="search" :placeholder="t('characterLibrarySearch')" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-8 pr-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
        </div>
        <select v-model="ruleFilter" class="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)]">
          <option value="">{{ t('all') }}</option>
          <option v-for="r in rules" :key="r.rule_id" :value="r.rule_id">{{ resolveRuleTitle(r as unknown as Record<string, unknown>, locale, r.rule_id) }}</option>
        </select>
        <select v-model="sortBy" class="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)]">
          <option value="recent">{{ t('sortRecent') }}</option>
          <option value="name">{{ t('sortName') }}</option>
          <option value="level">{{ t('cardSortLevel') }}</option>
        </select>
        <DfButton size="xs" :variant="batchMode ? 'accent-soft' : 'outline'" @click="batchMode = !batchMode; selectedIds = []">
          <CheckSquare class="h-3.5 w-3.5" /><span>{{ t('batchSelect') }}</span>
        </DfButton>
        <div class="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-0.5">
          <button type="button" class="h-7 w-7 rounded-md grid place-items-center cursor-pointer" :class="viewMode === 'grid' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'" @click="viewMode = 'grid'"><LayoutGrid class="h-3.5 w-3.5" /></button>
          <button type="button" class="h-7 w-7 rounded-md grid place-items-center cursor-pointer" :class="viewMode === 'list' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'" @click="viewMode = 'list'"><List class="h-3.5 w-3.5" /></button>
        </div>
      </div>
    </div>

    <!-- Batch Actions Bar -->
    <div v-if="batchMode && activeTab === 'library'" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
      <div class="flex items-center gap-2">
        <strong class="text-[var(--accent-strong)]">{{ selectedIds.length }}</strong>
        <button type="button" class="underline cursor-pointer" @click="selectedIds = filteredCards.map(cardId)">{{ t('selectAll') }}</button>
        <button type="button" class="underline cursor-pointer" @click="selectedIds = []">{{ t('clearSelection') }}</button>
      </div>
      <div class="flex items-center gap-2">
        <DfButton size="xs" variant="outline" :disabled="!selectedIds.length" @click="batchExportSelected"><Download class="h-3.5 w-3.5" /><span>{{ t('export') }}</span></DfButton>
        <DfButton size="xs" variant="danger" :disabled="!selectedIds.length" @click="batchDeleteSelected"><Trash2 class="h-3.5 w-3.5" /><span>{{ t('deleteSelected') }}</span></DfButton>
      </div>
    </div>

    <!-- TAB 1: Library Cards -->
    <template v-if="activeTab === 'library'">
      <p v-if="!filteredCards.length" class="rounded-xl border border-dashed border-[var(--border-default)] bg-[var(--bg-surface-1)] py-14 text-center text-xs text-[var(--text-muted)]">
        {{ t('noSharedCards') }}
      </p>
      <div v-else :class="viewMode === 'grid' ? 'grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5' : 'space-y-2'">
        <article
          v-for="c in filteredCards"
          :key="cardId(c)"
          class="rounded-xl border bg-[var(--bg-surface-1)] p-4 transition-colors"
          :class="[
            viewMode === 'list' ? 'flex items-center justify-between gap-4' : 'flex flex-col justify-between gap-3',
            selectedIds.includes(cardId(c)) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/30' : 'border-[var(--border-subtle)] hover:border-[var(--accent-border)]',
          ]"
          @click="batchMode ? toggleSelect(cardId(c)) : undefined"
        >
          <div class="flex items-start gap-3 min-w-0">
            <input v-if="batchMode" type="checkbox" :checked="selectedIds.includes(cardId(c))" class="mt-1 accent-[var(--accent)]" @click.stop="toggleSelect(cardId(c))" />
            <button
              type="button"
              :title="t('portraitPicker')"
              class="df-medallion group relative h-11 w-11 rounded-xl overflow-hidden grid place-items-center df-display text-base font-bold text-[var(--accent-strong)] shrink-0 cursor-pointer hover:ring-2 hover:ring-[var(--accent-strong)] transition-all"
              @click.stop="openQuickPortrait(c)"
            >
              <img v-if="c.portrait?.url" :src="c.portrait.url" :alt="c.character_name" class="h-full w-full object-cover" />
              <span v-else>{{ (c.character_name || '?').slice(0, 1).toUpperCase() }}</span>
              <span class="absolute inset-0 bg-black/45 opacity-0 group-hover:opacity-100 transition-opacity grid place-items-center">
                <ImagePlus class="h-4 w-4 text-white" />
              </span>
            </button>
            <div class="min-w-0 flex-1 space-y-1.5">
              <div class="flex items-center gap-2 flex-wrap">
                <h3 class="text-[14.5px] font-bold text-[var(--text-primary)] truncate">{{ c.character_name }}</h3>
                <span v-if="c.card_preview?.level || c.level" class="text-[10.5px] px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold">Lv.{{ c.card_preview?.level || c.level }}</span>
                <span v-if="c.rule_id" class="text-[10.5px] px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] text-[var(--text-secondary)] truncate max-w-[140px]">
                  {{ resolveRuleTitleById(c.rule_id, rules, locale) }}
                </span>
              </div>
              <p class="text-[11.5px] text-[var(--text-muted)] truncate">
                {{ c.card_preview?.subtitle || [c.race, c.class].filter(Boolean).join(' · ') }}
              </p>
              <div v-if="cardTopStats(c).length" class="flex flex-wrap gap-1">
                <span v-for="st in cardTopStats(c)" :key="st.label" class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[10.5px] font-mono text-[var(--text-secondary)]">
                  {{ st.label }} <strong class="text-[var(--accent-strong)]">{{ st.value }}</strong>
                </span>
              </div>
              <p v-if="viewMode === 'grid' && (c.card_preview?.tagline || c.background)" class="text-xs text-[var(--text-secondary)] line-clamp-2">
                {{ c.card_preview?.tagline || c.background }}
              </p>
            </div>
          </div>

          <div v-if="!batchMode" class="flex items-center gap-1.5 shrink-0" :class="viewMode === 'grid' ? 'pt-3 border-t border-[var(--border-subtle)] justify-end' : ''">
            <DfButton size="xs" @click="openEdit(c)"><Edit3 class="h-3 w-3" /><span>{{ t('edit') }}</span></DfButton>
            <DfButton size="xs" variant="outline" @click="exportCard(c)"><Download class="h-3 w-3" /><span>{{ t('export') }}</span></DfButton>
            <DfButton size="xs" variant="danger" @click="deleteCard(c)"><Trash2 class="h-3 w-3" /><span>{{ t('delete') }}</span></DfButton>
          </div>
        </article>
      </div>
    </template>

    <!-- TAB 2: Current Save Characters + Sheet Proposals + NPCs -->
    <template v-else-if="activeTab === 'current'">
      <div class="space-y-4">
        <section v-if="proposals.length" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 p-4 space-y-2.5">
          <h3 class="text-xs font-bold text-[var(--accent-strong)]">{{ t('sheetProposalsTitle') }} ({{ proposals.length }})</h3>
          <div v-for="pr in proposals" :key="String(pr.id || pr.proposal_id)" class="rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] p-3 flex items-center justify-between gap-3 text-xs">
            <div class="min-w-0">
              <strong class="block text-[var(--text-primary)]">{{ pr.character_name || pr.summary || pr.id }}</strong>
              <span class="text-[var(--text-muted)]">{{ pr.reason || pr.description || '' }}</span>
            </div>
            <div class="flex gap-1.5 shrink-0">
              <DfButton size="xs" variant="primary" @click="resolveProposal(String(pr.id || pr.proposal_id), true)"><Check class="h-3 w-3" /><span>{{ t('approve') }}</span></DfButton>
              <DfButton size="xs" variant="danger" @click="resolveProposal(String(pr.id || pr.proposal_id), false)"><X class="h-3 w-3" /><span>{{ t('reject') }}</span></DfButton>
            </div>
          </div>
        </section>

        <p v-if="!currentPlayers.length" class="rounded-xl border border-dashed border-[var(--border-default)] bg-[var(--bg-surface-1)] py-14 text-center text-xs text-[var(--text-muted)]">
          {{ t('noCharacters') }}
        </p>
        <div v-else class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          <article v-for="p in currentPlayers" :key="p.user_id" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-[15px] font-bold text-[var(--text-primary)]">{{ p.character_name }}</strong>
              <span class="text-xs px-2 py-0.5 rounded-full bg-[var(--success-soft)] text-[var(--success)]">Lv.{{ p.character_sheet?.level || 1 }}</span>
            </div>
            <p class="text-xs text-[var(--text-muted)]">
              {{ [p.character_sheet?.race, p.character_sheet?.class].filter(Boolean).join(' · ') }}
              <span v-if="p.character_sheet?.max_hp"> · HP {{ p.character_sheet.hp }}/{{ p.character_sheet.max_hp }}</span>
            </p>
            <p v-if="p.character_sheet?.background" class="text-xs text-[var(--text-secondary)] line-clamp-3">{{ p.character_sheet.background }}</p>
          </article>
        </div>

        <section v-if="currentNpcs.length" class="space-y-2.5 pt-2">
          <h3 class="text-xs font-semibold text-[var(--text-secondary)]">NPC ({{ currentNpcs.length }})</h3>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
            <article v-for="(npc, i) in currentNpcs" :key="String(npc.id || i)" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-1">
              <strong class="block text-xs font-bold text-[var(--text-primary)]">{{ npc.character_name || npc.name }}</strong>
              <p class="text-[11.5px] text-[var(--text-muted)] line-clamp-3">{{ npc.description || npc.background || npc.role }}</p>
            </article>
          </div>
        </section>
      </div>
    </template>

    <!-- TAB 3: Local Card Vault & Player Passport -->
    <LocalCardVaultPanel v-else />

    <!-- 4-Step Character Creation / Edit Modal -->
    <DfModal :open="Boolean(editing)" :title="editing && cardId(editing) ? t('editCharacterCard') : t('newCharacterCard')" width="max-w-xl" @close="editing = null">
      <div v-if="editing" class="space-y-4">
        <!-- Authoritative Card Profile Summary & Advancement -->
        <div v-if="editingIsAuthoritative && editingAuthoritativeSummary" class="rounded-xl border border-[var(--accent-border)]/50 bg-[var(--accent-soft)]/30 p-3.5 space-y-2.5 text-xs">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <strong class="text-[var(--accent-strong)]">Lv.{{ editingAuthoritativeSummary.level }}</strong>
              <span v-if="editingAuthoritativeSummary.maxHp" class="font-mono text-[var(--text-primary)]">HP {{ editingAuthoritativeSummary.hp ?? editingAuthoritativeSummary.maxHp }}/{{ editingAuthoritativeSummary.maxHp }}</span>
              <span v-if="editingAuthoritativeSummary.ac !== undefined" class="font-mono text-[var(--text-secondary)]">AC {{ editingAuthoritativeSummary.ac }}</span>
            </div>
            <div class="flex gap-1.5">
              <DfButton size="xs" variant="outline" :loading="cardAdvBusy" @click="previewCardAdvancement">{{ t('levelUpPreview') }}</DfButton>
              <DfButton v-if="cardAdvPreview" size="xs" variant="primary" :loading="cardAdvBusy" @click="applyCardAdvancement">{{ t('applyLevelUp') }}</DfButton>
            </div>
          </div>
          <div v-if="editingAuthoritativeSummary.attrs.length" class="flex flex-wrap gap-1.5">
            <span v-for="a in editingAuthoritativeSummary.attrs" :key="a.key" class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[11px]">
              {{ a.key }} <strong class="text-[var(--accent-strong)]">{{ a.val }}</strong>
            </span>
          </div>
        </div>

        <div v-if="!editingIsAuthoritative" class="grid grid-cols-4 gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 text-[11px]">
          <button v-for="n in ([1, 2, 3, 4] as const)" :key="n" type="button" class="h-7 rounded-lg font-medium cursor-pointer" :class="editStep === n ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="editStep = n">
            {{ n === 1 ? t('character') : n === 2 ? t('cardStatsLabel') : n === 3 ? t('skills') : t('inventory') }}
          </button>
        </div>

        <!-- Step 1: Identity & Portrait -->
        <template v-if="editStep === 1">
          <div class="flex items-center gap-3">
            <div class="h-14 w-14 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] overflow-hidden grid place-items-center shrink-0">
              <img v-if="editingPortrait?.url" :src="editingPortrait.url" :alt="editing.character_name" class="h-full w-full object-cover" />
              <User v-else class="h-6 w-6 text-[var(--text-muted)]" />
            </div>
            <DfButton size="xs" variant="outline" @click="portraitPickerOpen = true">
              <ImagePlus class="h-3.5 w-3.5" /><span>{{ t('portraitPicker') }}</span>
            </DfButton>
          </div>
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('characterName') }}</label>
            <DfInput v-model="editing.character_name" />
          </div>
          <div v-if="!cardId(editing)" class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('ruleSystem') }}</label>
            <select v-model="editing.rule_id" class="h-[34px] w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[13px] text-[var(--text-primary)]">
              <option v-for="r in rules" :key="r.rule_id" :value="r.rule_id">{{ resolveRuleTitle(r as unknown as Record<string, unknown>, locale, r.rule_id) }}</option>
            </select>
          </div>
          <div v-if="!cardId(editing) && builderDiscovery.quickPresets.length" class="space-y-1.5 rounded-xl border border-[var(--accent-border)]/40 bg-[var(--accent-soft)]/35 p-3">
            <label class="text-[11px] font-semibold text-[var(--accent-strong)]">{{ t('chooseTemplate') }}</label>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
              <button
                v-for="preset in builderDiscovery.quickPresets"
                :key="preset.id"
                type="button"
                class="rounded-lg border px-2.5 py-2 text-left transition-colors cursor-pointer"
                :class="selectedPresetId === preset.id
                  ? 'border-[var(--accent-border)] bg-[var(--bg-surface-1)] text-[var(--text-primary)]'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 text-[var(--text-secondary)] hover:border-[var(--accent-border)]/60'"
                @click="selectedPresetId = preset.id"
              >
                <div class="text-xs font-semibold truncate">{{ preset.name }}</div>
                <div v-if="preset.summary" class="text-[10.5px] text-[var(--text-muted)] line-clamp-1 mt-0.5">{{ preset.summary }}</div>
              </button>
            </div>
          </div>
          <div class="grid grid-cols-2 gap-3">
            <div class="space-y-1"><label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('originIdentity') }}</label><DfInput v-model="editing.race" /></div>
            <div class="space-y-1"><label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('classRole') }}</label><DfInput v-model="editing.class" /></div>
          </div>
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('background') }}</label>
            <textarea v-model="editing.background" rows="3" class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 text-[13px] text-[var(--text-primary)] outline-none" />
          </div>
        </template>

        <!-- Step 2: Attributes + Roller -->
        <template v-else-if="editStep === 2">
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('builderRollAbilities') }}</span>
            <div class="flex gap-1.5">
              <DfButton size="xs" variant="outline" @click="customAttrs.push({ key: `STAT_${customAttrs.length + 1}`, value: 10 })"><Plus class="h-3 w-3" /></DfButton>
              <DfButton size="xs" variant="accent-soft" :loading="rollingAbilities" @click="rollAbilitiesForRule"><Dices class="h-3.5 w-3.5" /><span>{{ t('rollAction') }}</span></DfButton>
            </div>
          </div>
          <div v-if="rolledScores.length" class="flex flex-wrap gap-1.5">
            <span v-for="(v, i) in rolledScores" :key="i" class="px-2 py-0.5 rounded-md bg-[var(--accent-soft)] border border-[var(--accent-border)] text-xs font-mono font-bold text-[var(--accent-strong)]">{{ v }}</span>
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
            <div v-for="(row, i) in customAttrs" :key="i" class="space-y-0.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2">
              <input v-model="row.key" class="w-full bg-transparent text-[10.5px] font-semibold uppercase text-[var(--text-muted)] outline-none" />
              <input v-model.number="row.value" type="number" class="h-8 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs font-mono text-[var(--text-primary)] outline-none" />
            </div>
          </div>
        </template>

        <!-- Step 3: Skills & Currency -->
        <template v-else-if="editStep === 3">
          <div class="flex items-center justify-between">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('skills') }}</label>
            <DfButton size="xs" variant="outline" @click="customSkills.push({ name: '', value: 0 })"><Plus class="h-3 w-3" /></DfButton>
          </div>
          <div class="space-y-2 max-h-48 overflow-y-auto">
            <div v-for="(sk, i) in customSkills" :key="i" class="flex items-center gap-2">
              <DfInput v-model="sk.name" :placeholder="t('cardSkillPlaceholder')" class="flex-1" />
              <input v-model.number="sk.value" type="number" class="h-9 w-20 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs font-mono" />
              <button type="button" class="text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="customSkills.splice(i, 1)"><Trash2 class="h-3.5 w-3.5" /></button>
            </div>
          </div>
          <div class="space-y-1 pt-2 border-t border-[var(--border-subtle)]">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('cardCurrencyLabel') }}</label>
            <input v-model.number="customGold" type="number" class="h-9 w-40 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs font-mono" />
          </div>
        </template>

        <!-- Step 4: Equipment & Inventory -->
        <template v-else>
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('cardEquipmentLabel') }}</label>
            <DfInput v-model="customEquipment" :placeholder="t('cardEquipmentPlaceholder')" />
          </div>
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('inventory') }}</label>
            <textarea v-model="customInventory" rows="3" :placeholder="t('cardInventoryPlaceholder')" class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 text-xs text-[var(--text-primary)] outline-none" />
          </div>
        </template>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="editing = null">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" @click="saveCard">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <PortraitPickerModal
      :open="portraitPickerOpen"
      :character-name="quickPortraitCard?.character_name || editing?.character_name"
      @close="portraitPickerOpen = false; quickPortraitCard = null"
      @select="onPortraitSelected"
    />

    <!-- SillyTavern / Card Import Modal -->
    <DfModal :open="importModalOpen" :title="t('import')" width="max-w-md" @close="importModalOpen = false">
      <div class="space-y-3 text-xs">
        <input type="file" accept=".json,.png,application/json,image/png" class="w-full text-xs" @change="importFile = ($event.target as HTMLInputElement).files?.[0] || null" />
        <div class="flex gap-2">
          <button type="button" class="flex-1 h-8 rounded-lg border cursor-pointer" :class="importTarget === 'shared' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="importTarget = 'shared'">{{ t('sharedCharacterLibrary') }}</button>
          <button type="button" class="flex-1 h-8 rounded-lg border cursor-pointer" :class="importTarget === 'npc' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="importTarget = 'npc'">NPC</button>
        </div>
        <label class="inline-flex items-center gap-2 cursor-pointer">
          <input v-model="importEmbeddedLore" type="checkbox" class="accent-[var(--accent)]" />
          <span>{{ t('lorebook') }}</span>
        </label>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="importModalOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="importing" :disabled="!importFile" @click="submitImportModal">{{ t('import') }}</DfButton>
      </template>
    </DfModal>

    <!-- AI Character Craft Modal -->
    <DfModal :open="aiModalOpen" :title="t('aiGenerateCharacter')" width="max-w-md" @close="aiModalOpen = false">
      <div class="space-y-3">
        <textarea v-model="aiPrompt" rows="4" :placeholder="t('characterNamePlaceholder')" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs text-[var(--text-primary)] outline-none" />
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="aiModalOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="aiBusy" :disabled="!aiPrompt.trim()" @click="doAiGenerateCharacter">
          <Sparkles class="h-3.5 w-3.5" /><span>{{ t('aiGenerateCharacter') }}</span>
        </DfButton>
      </template>
    </DfModal>
  </DfPageShell>
</template>
