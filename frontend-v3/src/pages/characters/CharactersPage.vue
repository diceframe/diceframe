<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  CheckSquare,
  Download,
  Edit3,
  ImagePlus,
  LayoutGrid,
  List,
  Plus,
  RefreshCw,
  Search,
  Share2,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import CharacterBatchBar from './CharacterBatchBar.vue'
import CharacterCardEditorModal from './CharacterCardEditorModal.vue'
import CurrentGameRosterTab from './CurrentGameRosterTab.vue'
import LocalCardVaultPanel from './LocalCardVaultPanel.vue'
import PortraitPickerModal from './PortraitPickerModal.vue'
import { isNsfwCard } from './characterSchemaHelper'
import { catalogApi, charactersApi, gamesApi, generationApi, lorebookApi } from '@/api/endpoints'
import { errorMessage, getCurrentGameKey, peekApiCache } from '@/api/client'
import { AGENT_DOMAIN_REFRESH_EVENT } from '@/features/assistant/agentNavigation'
import { downloadResponse, fileToRawBase64 } from '@/lib/browser'
import type { CharacterCard, CharacterPortrait, PlayerSeat, RuleSummary, WorldSummary } from '@/api/types'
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

const cachedCards = peekApiCache<{ cards?: CharacterCard[] }>('/character-cards')
const cachedRules = peekApiCache<{ rules?: RuleSummary[] }>('/rules')
const cards = ref<CharacterCard[]>(cachedCards?.cards || [])
const rules = ref<RuleSummary[]>(cachedRules?.rules || [])
const currentPlayers = ref<PlayerSeat[]>([])
const currentNpcs = ref<Array<Record<string, unknown>>>([])
const proposals = ref<Array<Record<string, unknown>>>([])
const loading = ref(!cachedCards)
const loaded = ref(Boolean(cachedCards))
const loadError = ref('')

// Batch mode
const batchMode = ref(false)
const selectedIds = ref<string[]>([])
const batchShareBusy = ref(false)

// Editor & quick portrait
const editing = ref<CharacterCard | null>(null)
const portraitPickerOpen = ref(false)
const quickPortraitCard = ref<CharacterCard | null>(null)

// SillyTavern / JSON Import Modal (with NPC Target World picker)
const importModalOpen = ref(false)
const importFile = ref<File | null>(null)
const importTarget = ref<'shared' | 'npc'>('shared')
const importWorlds = ref<WorldSummary[]>([])
const importWorldId = ref('')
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

function isPluginCard(c: CharacterCard): boolean {
  return Boolean((c as unknown as Record<string, unknown>).source_plugin)
}

function isCardShared(c: CharacterCard): boolean {
  const rec = c as unknown as Record<string, unknown>
  return Boolean(rec.source_plugin || rec.owner_scope === 'shared')
}

async function toggleCardShared(c: CharacterCard) {
  const id = cardId(c)
  if (!id || isPluginCard(c)) return
  const nextScope = isCardShared(c) ? '' : 'shared'
  try {
    await charactersApi.updateCard(id, { owner_scope: nextScope })
    toast.success(nextScope === 'shared' ? t('cardSharedEnabledToast') : t('cardSharedDisabledToast'))
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err))
  }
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
    loaded.value = true
  } catch (err) {
    loadError.value = errorMessage(err)
    toast.error(loadError.value)
  } finally {
    loading.value = false
  }
}

async function openImportModal() {
  importModalOpen.value = true
  importFile.value = null
  try {
    const res = await lorebookApi.worlds()
    importWorlds.value = res.worlds || res.templates || []
    if (!importWorldId.value && importWorlds.value.length) {
      importWorldId.value = String(importWorlds.value[0].id || importWorlds.value[0].world_id || '')
    }
  } catch {
    importWorlds.value = []
  }
}

function openQuickPortrait(c: CharacterCard) {
  quickPortraitCard.value = c
  portraitPickerOpen.value = true
}

async function onQuickPortraitSelected(portrait: CharacterPortrait | null) {
  const target = quickPortraitCard.value
  quickPortraitCard.value = null
  if (!target) return
  const id = cardId(target)
  if (!id) return
  try {
    const isAuth = Boolean((target as unknown as Record<string, unknown>).ruleset_character)
    if (isAuth) await charactersApi.updateCardProfile(id, { portrait })
    else await charactersApi.updateCard(id, { portrait })
    toast.success(t('characterSaved'))
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

function toggleSelect(id: string) {
  if (selectedIds.value.includes(id)) selectedIds.value = selectedIds.value.filter(x => x !== id)
  else selectedIds.value = [...selectedIds.value, id]
}

async function batchSetShared(shared: boolean) {
  if (!selectedIds.value.length || batchShareBusy.value) return
  const byId = new Map(cards.value.map(c => [cardId(c), c]))
  const targets: string[] = []
  let skipped = 0
  for (const id of selectedIds.value) {
    const card = byId.get(id)
    if (!card) continue
    const rec = card as unknown as Record<string, unknown>
    const scope = String(rec.owner_scope || '')
    if (isPluginCard(card) || scope.startsWith('passport:')) {
      skipped += 1
      continue
    }
    targets.push(id)
  }
  if (!targets.length) {
    toast.warning(t('cardBatchShareNoneEligible'))
    return
  }
  batchShareBusy.value = true
  try {
    const nextScope = shared ? 'shared' : ''
    const results = await Promise.allSettled(
      targets.map(id => charactersApi.updateCard(id, { owner_scope: nextScope })),
    )
    const okCount = results.filter(r => r.status === 'fulfilled').length
    const failed = results.length - okCount
    if (failed > 0 || skipped > 0) {
      toast.warning(t('cardBatchSharePartial', { ok: okCount, skipped: skipped + failed }))
    } else {
      toast.success(t(shared ? 'cardBatchShareEnabledSummary' : 'cardBatchShareDisabledSummary', { count: okCount }))
    }
    await loadAll()
  } finally {
    batchShareBusy.value = false
  }
}

async function batchExportSelected() {
  if (!selectedIds.value.length) return
  try {
    const res = await charactersApi.exportCards(selectedIds.value)
    const ext = selectedIds.value.length > 1 ? 'zip' : 'json'
    await downloadResponse(res, `diceframe-cards-${selectedIds.value.length}.${ext}`)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function batchDeleteSelected() {
  if (!selectedIds.value.length) return
  const ok = await toast.confirm({ title: t('deleteSelected'), content: `${selectedIds.value.length}`, danger: true })
  if (!ok) return
  const results = await Promise.allSettled(selectedIds.value.map(id => charactersApi.deleteCard(id)))
  const failed = results.filter(r => r.status === 'rejected').length
  selectedIds.value = []
  batchMode.value = false
  if (failed) toast.warning(`${results.length - failed}/${results.length}`)
  else toast.success(t('deleted'))
  await loadAll()
}

function openCreate() {
  editing.value = {
    character_name: '',
    rule_id: rules.value[0]?.rule_id || '',
    race: '',
    class: '',
    background: '',
  }
}

function openEdit(c: CharacterCard) {
  editing.value = { ...c }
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
    await downloadResponse(res, `${c.character_name || 'character'}.json`)
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function submitImportModal() {
  if (!importFile.value) return
  if (importTarget.value === 'npc' && !importWorldId.value) {
    toast.error(t('tavernImportPickWorld'))
    return
  }
  importing.value = true
  try {
    const fileData = await fileToRawBase64(importFile.value)
    const res = await charactersApi.importCards({
      file_name: importFile.value.name,
      file_data: fileData,
      target: importTarget.value === 'npc' ? 'npc' : 'character_card',
      include_character_book: importEmbeddedLore.value,
      ...(importTarget.value === 'npc' && importWorldId.value ? { world_id: importWorldId.value } : {}),
    })
    importModalOpen.value = false
    importFile.value = null
    const rec = res as Record<string, unknown>
    const importedCount = typeof rec.imported === 'number' ? rec.imported : 0
    const skippedList = Array.isArray(rec.skipped) ? rec.skipped : []
    if (importedCount > 0 && skippedList.length > 0) {
      toast.warning(t('cardBatchImportPartial', { imported: importedCount, skipped: skippedList.length }))
    } else if (importedCount > 1) {
      toast.success(t('cardBatchImportCount', { imported: importedCount }))
    } else {
      toast.success(t('importSuccess'))
    }
    if (res.nsfw_warning) toast.warning(t('tavernImportNsfwWarning'))
    await loadAll()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    importing.value = false
  }
}

async function doAiGenerateCharacter() {
  if (!aiPrompt.value.trim()) return
  aiBusy.value = true
  try {
    const res = await generationApi.generateCharacter(aiPrompt.value.trim(), rules.value[0]?.rule_id || '')
    const ch = (res.character || {}) as Record<string, unknown>
    aiModalOpen.value = false
    aiPrompt.value = ''
    editing.value = {
      character_name: String(res.character_name || ch.character_name || ch.name || ''),
      rule_id: String(ch.rule_id || rules.value[0]?.rule_id || ''),
      race: String(ch.race || ''),
      class: String(ch.class || ''),
      background: String(ch.background || ch.description || ''),
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    aiBusy.value = false
  }
}

function onAgentRefresh() { void loadAll() }

watch(() => route.query.pane, (p) => {
  if (p === 'current' || p === 'library' || p === 'vault') activeTab.value = p
}, { immediate: true })

onMounted(() => {
  void loadAll()
  if (typeof window !== 'undefined') {
    window.addEventListener(AGENT_DOMAIN_REFRESH_EVENT, onAgentRefresh)
  }
})

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener(AGENT_DOMAIN_REFRESH_EVENT, onAgentRefresh)
  }
})
</script>

<template>
  <DfPageShell eyebrow="CHARACTER VAULT" :title="t('characterManagement')" :subtitle="t('charactersSubtitle')">
    <template #actions>
      <router-link to="/dnd5e-import">
        <DfButton size="sm" variant="outline"><Upload class="h-4 w-4" /><span>{{ t('dnd5eImportTitle') }}</span></DfButton>
      </router-link>
      <DfButton size="sm" variant="outline" @click="openImportModal"><Upload class="h-4 w-4" /><span>{{ t('import') }}</span></DfButton>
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
    <CharacterBatchBar
      v-if="batchMode && activeTab === 'library'"
      :selected-count="selectedIds.length"
      :busy="batchShareBusy"
      @select-all="selectedIds = filteredCards.map(cardId)"
      @clear="selectedIds = []"
      @share="batchSetShared(true)"
      @unshare="batchSetShared(false)"
      @export="batchExportSelected"
      @delete="batchDeleteSelected"
    />

    <!-- TAB 1: Library Cards -->
    <DfLoadingState v-if="activeTab === 'library'" :loading="loading" :loaded="loaded" :error="loadError" variant="cards" :count="6" @retry="loadAll">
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
              class="group relative h-11 w-11 rounded-full overflow-hidden shrink-0 cursor-pointer hover:ring-2 hover:ring-[var(--accent-strong)] transition-all"
              @click.stop="openQuickPortrait(c)"
            >
              <PortraitImage
                :portrait="c.portrait"
                :rule-id="c.rule_id"
                :seed="cardId(c) || c.character_name"
                :name="c.character_name"
                :size="44"
              />
              <span class="absolute inset-0 bg-black/45 opacity-0 group-hover:opacity-100 transition-opacity grid place-items-center">
                <ImagePlus class="h-4 w-4 text-white" />
              </span>
            </button>
            <div class="min-w-0 flex-1 space-y-1.5">
              <div class="flex items-center gap-2 flex-wrap">
                <h3 class="text-[14.5px] font-bold text-[var(--text-primary)] truncate">{{ c.character_name }}</h3>
                <span v-if="isNsfwCard(c)" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--danger-soft)] border border-[var(--danger)]/40 text-[var(--danger)] font-bold">
                  {{ t('cardNsfwBadge') }}
                </span>
                <span v-if="c.card_preview?.level || c.level" class="text-[10.5px] px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold">Lv.{{ c.card_preview?.level || c.level }}</span>
                <span v-if="isCardShared(c)" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--success)]/15 border border-[var(--success)]/40 text-[var(--success)] font-semibold">
                  {{ t('cardSharedBadge') }}
                </span>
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

          <div v-if="!batchMode" class="flex flex-wrap items-center gap-1.5 shrink-0" :class="viewMode === 'grid' ? 'pt-3 border-t border-[var(--border-subtle)] justify-end' : ''">
            <DfButton
              v-if="!isPluginCard(c)"
              size="xs"
              :variant="isCardShared(c) ? 'accent-soft' : 'outline'"
              :title="isCardShared(c) ? t('cardShareToggleOff') : t('cardShareToggleOn')"
              @click="toggleCardShared(c)"
            >
              <Share2 class="h-3 w-3" /><span>{{ isCardShared(c) ? t('cardSharePublic') : t('cardSharePrivate') }}</span>
            </DfButton>
            <DfButton size="xs" @click="openEdit(c)"><Edit3 class="h-3 w-3" /><span>{{ t('edit') }}</span></DfButton>
            <DfButton size="xs" variant="outline" @click="exportCard(c)"><Download class="h-3 w-3" /><span>{{ t('export') }}</span></DfButton>
            <DfButton size="xs" variant="danger" @click="deleteCard(c)"><Trash2 class="h-3 w-3" /><span>{{ t('delete') }}</span></DfButton>
          </div>
        </article>
      </div>
    </DfLoadingState>

    <!-- TAB 2: Interactive Current Game Roster -->
    <CurrentGameRosterTab
      v-else-if="activeTab === 'current'"
      :game-key="gameKey"
      :players="currentPlayers"
      :npcs="currentNpcs"
      :proposals="proposals"
      @refresh="loadAll"
    />

    <!-- TAB 3: Local Card Vault & Player Passport -->
    <LocalCardVaultPanel v-else />

    <!-- Character Card Editor Modal (Schema Budget, Structured Equipment, Voice/Roleplay, GenericBuilder) -->
    <CharacterCardEditorModal
      :card="editing"
      :rules="rules"
      @close="editing = null"
      @saved="loadAll"
    />

    <PortraitPickerModal
      :open="portraitPickerOpen"
      :character-name="quickPortraitCard?.character_name"
      @close="portraitPickerOpen = false; quickPortraitCard = null"
      @select="onQuickPortraitSelected"
    />

    <!-- SillyTavern / Card Import Modal with NPC Target World Picker -->
    <DfModal :open="importModalOpen" :title="t('import')" width="max-w-md" @close="importModalOpen = false">
      <div class="space-y-3 text-xs">
        <DfFilePicker v-model:file="importFile" accept=".json,.png,.zip,application/json,image/png,application/zip" />
        <div class="flex gap-2">
          <button type="button" class="flex-1 h-8 rounded-lg border cursor-pointer" :class="importTarget === 'shared' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="importTarget = 'shared'">{{ t('sharedCharacterLibrary') }}</button>
          <button type="button" class="flex-1 h-8 rounded-lg border cursor-pointer" :class="importTarget === 'npc' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="importTarget = 'npc'">NPC</button>
        </div>
        <div v-if="importTarget === 'npc'" class="space-y-1">
          <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('tavernImportTargetWorld') }}</label>
          <DfSelect v-model="importWorldId" size="sm">
            <option value="">{{ t('tavernImportPickWorld') }}</option>
            <option v-for="w in importWorlds" :key="String(w.id || w.world_id)" :value="String(w.id || w.world_id)">
              {{ w.name || w.world_name || w.id }}
            </option>
          </DfSelect>
          <p v-if="!importWorlds.length" class="text-[11px] text-[var(--text-muted)]">{{ t('tavernImportNoWorlds') }}</p>
        </div>
        <label class="inline-flex items-center gap-2 cursor-pointer">
          <input v-model="importEmbeddedLore" type="checkbox" class="accent-[var(--accent)]" />
          <span>{{ t('lorebook') }}</span>
        </label>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="importModalOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="importing" :disabled="!importFile || (importTarget === 'npc' && !importWorldId)" @click="submitImportModal">{{ t('import') }}</DfButton>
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
