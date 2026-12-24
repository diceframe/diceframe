<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Plus, RefreshCw, Sparkles, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import CharacterAiGenerateModal from './CharacterAiGenerateModal.vue'
import CharacterBatchBar from './CharacterBatchBar.vue'
import CharacterCardEditorModal from './CharacterCardEditorModal.vue'
import CharacterCardItem from './CharacterCardItem.vue'
import CharacterImportModal from './CharacterImportModal.vue'
import CharactersLibraryToolbar from './CharactersLibraryToolbar.vue'
import CurrentGameRosterTab from './CurrentGameRosterTab.vue'
import LocalCardVaultPanel from './LocalCardVaultPanel.vue'
import PortraitPickerModal from './PortraitPickerModal.vue'
import { catalogApi, charactersApi, gamesApi, generationApi, lorebookApi } from '@/api/endpoints'
import { errorMessage, getCurrentGameKey, peekApiCache } from '@/api/client'
import { AGENT_DOMAIN_REFRESH_EVENT } from '@/features/assistant/agentNavigation'
import { downloadResponse, fileToRawBase64 } from '@/lib/browser'
import type { CharacterCard, CharacterPortrait, PlayerSeat, RuleSummary, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { cardId, filterAndSortCards, isCardShared, isPluginCard, selectBatchShareTargets } from './characterCardList'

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

const filteredCards = computed(() => filterAndSortCards(cards.value, {
  search: search.value,
  ruleFilter: ruleFilter.value,
  sortBy: sortBy.value,
}))

let rulesSeq = 0
async function loadRules() {
  const seq = ++rulesSeq
  const language = locale.value
  try {
    const res = await catalogApi.rules(language)
    if (seq === rulesSeq && locale.value === language) rules.value = res.rules || []
  } catch (error) {
    if (seq === rulesSeq && locale.value === language) throw error
  }
}

let loadSeq = 0
async function loadAll() {
  const requestSeq = ++loadSeq
  const requestGame = gameKey.value
  const isCurrent = () => requestSeq === loadSeq && gameKey.value === requestGame
  loading.value = true
  try {
    const [cRes] = await Promise.all([charactersApi.listCards(), loadRules()])
    if (!isCurrent()) return
    cards.value = cRes.cards || []
    if (requestGame) {
      const [chRes, propRes] = await Promise.allSettled([
        gamesApi.characters(requestGame),
        gamesApi.sheetProposals(requestGame),
      ])
      // A roster response for a game the route already left must never be
      // combined with the newly selected game's key.
      if (!isCurrent()) return
      if (chRes.status === 'fulfilled') {
        currentPlayers.value = chRes.value.players || []
        currentNpcs.value = chRes.value.npcs || []
      }
      if (propRes.status === 'fulfilled') {
        proposals.value = propRes.value.proposals || []
      }
    } else {
      currentPlayers.value = []
      currentNpcs.value = []
      proposals.value = []
    }
    loaded.value = true
  } catch (err) {
    if (!isCurrent()) return
    loadError.value = errorMessage(err)
    toast.error(loadError.value)
  } finally {
    if (isCurrent()) loading.value = false
  }
}

watch(gameKey, (next, prev) => {
  if (next === prev) return
  // Clear the old game's roster and proposals before the new load resolves.
  currentPlayers.value = []
  currentNpcs.value = []
  proposals.value = []
  editing.value = null
  quickPortraitCard.value = null
  portraitPickerOpen.value = false
  void loadAll()
})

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
  const { targets, skipped } = selectBatchShareTargets(cards.value, selectedIds.value)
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
    const ruleId = rules.value[0]?.rule_id || ''
    const res = await generationApi.generateCharacter(aiPrompt.value.trim(), ruleId, locale.value)
    const ch = (res.character || {}) as Record<string, unknown>
    aiModalOpen.value = false
    aiPrompt.value = ''
    editing.value = {
      character_name: String(res.character_name || ch.character_name || ch.name || ''),
      rule_id: String(ch.rule_id || ruleId),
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

watch(locale, () => {
  void loadRules().catch(error => toast.error(errorMessage(error)))
})

onMounted(() => {
  void loadAll()
  if (typeof window !== 'undefined') {
    window.addEventListener(AGENT_DOMAIN_REFRESH_EVENT, onAgentRefresh)
  }
})

onBeforeUnmount(() => {
  rulesSeq++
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

    <CharactersLibraryToolbar
      v-model:tab="activeTab"
      v-model:search="search"
      v-model:rule="ruleFilter"
      v-model:sort="sortBy"
      v-model:view="viewMode"
      :cards-count="cards.length"
      :current-players-count="currentPlayers.length"
      :rules="rules"
      :locale="locale"
      :batch-mode="batchMode"
      @toggle-batch="batchMode = !batchMode; selectedIds = []"
    />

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
        <CharacterCardItem
          v-for="c in filteredCards"
          :key="cardId(c)"
          :card="c"
          :view-mode="viewMode"
          :batch-mode="batchMode"
          :selected="selectedIds.includes(cardId(c))"
          :rules="rules"
          :locale="locale"
          @toggle-select="toggleSelect(cardId(c))"
          @open-portrait="openQuickPortrait(c)"
          @toggle-share="toggleCardShared(c)"
          @edit="openEdit(c)"
          @export="exportCard(c)"
          @delete="deleteCard(c)"
        />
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
    <CharacterImportModal
      v-model:open="importModalOpen"
      v-model:file="importFile"
      v-model:target="importTarget"
      v-model:world="importWorldId"
      v-model:embedded="importEmbeddedLore"
      :importing="importing"
      :worlds="importWorlds"
      @submit="submitImportModal"
    />

    <!-- AI Character Craft Modal -->
    <CharacterAiGenerateModal
      v-model:open="aiModalOpen"
      v-model:prompt="aiPrompt"
      :busy="aiBusy"
      @generate="doAiGenerateCharacter"
    />
  </DfPageShell>
</template>
