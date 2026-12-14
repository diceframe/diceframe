<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  BookOpen,
  ChevronDown,
  Copy,
  Download,
  Edit3,
  FlaskConical,
  Globe,
  Link2,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { lorebookApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { LoreEntry, LorebookCard, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { loreTypeLabel, normalizeLoreType } from '@/lib/ruleDisplay'
import { useGamesStore } from '@/stores/useGamesStore'
import { useToastStore } from '@/stores/useToastStore'

const CANONICAL_TYPES = ['world', 'npc', 'location', 'faction', 'item', 'event', 'rule', 'concept', 'custom'] as const

const route = useRoute()
const { locale, t } = useAppLocale()
const gamesStore = useGamesStore()
const toast = useToastStore()

const worlds = ref<WorldSummary[]>([])
const books = ref<LorebookCard[]>([])
const entries = ref<LoreEntry[]>([])
const contentLang = ref<string>(locale.value.startsWith('zh') ? 'zh' : 'en')
const selectedWorldId = ref('')
const selectedBookId = ref('')
const selectedEntryId = ref('')

// Filters & Batch selection
const search = ref('')
const typeFilter = ref('all')
const statusFilter = ref<'all' | 'enabled' | 'disabled'>('all')
const visibilityFilter = ref<'all' | 'public' | 'gm' | 'characters'>('all')
const triggerFilter = ref<'all' | 'keyword' | 'always' | 'hybrid' | 'semantic'>('all')
const selectedEntryIds = ref<string[]>([])

const loading = ref(false)
const saving = ref(false)
const editing = ref<Record<string, unknown> | null>(null)
const showAdvanced = ref(false)

// World CRUD Modal
const worldModalOpen = ref(false)
const worldDraft = ref<{ id?: string; name: string; description: string }>({ name: '', description: '' })

// Book Settings & Bindings Modal
const createBookOpen = ref(false)
const newBookName = ref('')
const bookSettingsOpen = ref(false)
const bookSettingsDraft = ref<{ name: string; enabled: boolean; scan_depth: number; token_budget: number; recursive_scanning: boolean }>({
  name: '',
  enabled: true,
  scan_depth: 4,
  token_budget: 2048,
  recursive_scanning: false,
})
const bindingsOpen = ref(false)
const bindingsScope = ref<'world' | 'game' | 'character' | 'global'>('world')
const bindingsTarget = ref('')

// AI Generate Lore Modal
const aiGenOpen = ref(false)
const aiGenPrompt = ref('')
const aiGenCount = ref(4)
const aiGenBusy = ref(false)

// Perspective & Activation Inspector Modal
const previewOpen = ref(false)
const previewPerspective = ref<'gm' | 'party' | 'character'>('gm')
const previewSample = ref('')
const previewMatches = ref<Array<Record<string, unknown>>>([])
const previewTrace = ref<Array<Record<string, unknown>>>([])

// 2-Step Import Preview Modal
const importPreviewOpen = ref(false)
const importFile = ref<File | null>(null)
const importParsedPayload = ref<Record<string, unknown> | null>(null)
const importPreviewData = ref<{ name?: string; entries?: LoreEntry[]; plan_digest?: string } | null>(null)
const importBookInput = ref<HTMLInputElement | null>(null)

const visibleWorlds = computed(() => {
  if (contentLang.value === 'all') return worlds.value
  return worlds.value.filter(w => {
    const lang = String(w.language || '').toLowerCase()
    if (!lang) return true
    if (contentLang.value === 'zh') return lang.startsWith('zh')
    return lang.startsWith('en')
  })
})

const enabledBooksCount = computed(() => books.value.filter(b => (b as unknown as Record<string, unknown>).enabled !== false).length)

const typeCounts = computed<Record<string, number>>(() => {
  const counts: Record<string, number> = { all: entries.value.length }
  for (const tp of CANONICAL_TYPES) counts[tp] = 0
  for (const e of entries.value) {
    const norm = normalizeLoreType(e.type)
    counts[norm] = (counts[norm] || 0) + 1
  }
  return counts
})

const currentBook = computed(() => books.value.find(b => b.id === selectedBookId.value) || null)
const selectedEntry = computed(() => entries.value.find(e => e.id === selectedEntryId.value) || null)

const filteredEntries = computed(() => {
  const q = search.value.trim().toLowerCase()
  return entries.value.filter(e => {
    const rec = e as Record<string, unknown>
    if (typeFilter.value !== 'all' && normalizeLoreType(e.type) !== typeFilter.value) return false
    if (statusFilter.value === 'enabled' && e.enabled === false) return false
    if (statusFilter.value === 'disabled' && e.enabled !== false) return false
    const vis = String(rec.visibility || 'public')
    if (visibilityFilter.value !== 'all' && vis !== visibilityFilter.value) return false
    const trig = String(rec.trigger_mode || (rec.constant ? 'always' : 'keyword'))
    if (triggerFilter.value !== 'all' && trig !== triggerFilter.value) return false
    if (!q) return true
    const kw = Array.isArray(e.keywords) ? e.keywords.join(' ') : String(e.keywords || '')
    return `${e.name} ${e.content} ${kw}`.toLowerCase().includes(q)
  })
})

async function loadWorldsAndBooks() {
  loading.value = true
  try {
    const wRes = await lorebookApi.worlds()
    worlds.value = wRes.templates || wRes.worlds || []
    const queryWorld = String(route.query.world || gamesStore.activeGame?.world_id || '')
    const pool = visibleWorlds.value.length ? visibleWorlds.value : worlds.value
    if (!selectedWorldId.value || !pool.some(w => String(w.id || w.world_id) === selectedWorldId.value)) {
      const preferred = queryWorld && pool.find(w => String(w.id || w.world_id) === queryWorld)
      selectedWorldId.value = preferred
        ? String(preferred.id || preferred.world_id)
        : String(pool[0]?.id || pool[0]?.world_id || '')
    }
    const bRes = await lorebookApi.books(selectedWorldId.value || undefined)
    books.value = bRes.books || bRes.lorebooks || []
    if (!books.value.some(b => b.id === selectedBookId.value)) {
      selectedBookId.value = books.value[0]?.id || ''
    }
    await loadEntries()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

async function loadEntries() {
  selectedEntryIds.value = []
  if (!selectedBookId.value) {
    entries.value = []
    return
  }
  try {
    const res = await lorebookApi.entries(selectedBookId.value)
    entries.value = res.entries || []
    if (!entries.value.some(e => e.id === selectedEntryId.value)) {
      selectedEntryId.value = entries.value[0]?.id || ''
    }
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

function startNew() {
  showAdvanced.value = false
  editing.value = {
    name: '',
    type: 'world',
    content: '',
    keywords: '',
    enabled: true,
    trigger_mode: 'keyword',
    visibility: 'public',
    tier: 'normal',
    order: 100,
    priority: 10,
    probability: 100,
    scan_depth: 0,
    sticky: 0,
    cooldown: 0,
    delay: 0,
    selective: false,
    secondary_keys: '',
    use_regex: false,
    case_sensitive: false,
    connected_to: '',
    unreliable: false,
    prompt_slot: 'default',
  }
}

function startEdit(e: LoreEntry) {
  showAdvanced.value = false
  const rec = e as Record<string, unknown>
  editing.value = {
    ...rec,
    keywords: Array.isArray(e.keywords) ? e.keywords.join(', ') : String(e.keywords || ''),
    secondary_keys: Array.isArray(rec.secondary_keys) ? rec.secondary_keys.join(', ') : String(rec.secondary_keys || ''),
    connected_to: Array.isArray(rec.connected_to) ? rec.connected_to.join(', ') : String(rec.connected_to || ''),
    visible_to: Array.isArray(rec.visible_to) ? rec.visible_to.join(', ') : String(rec.visible_to || ''),
    trigger_mode: String(rec.trigger_mode || 'keyword'),
    visibility: String(rec.visibility || 'public'),
    tier: String(rec.tier || 'normal'),
    order: Number(rec.order ?? 100),
    priority: Number(rec.priority ?? 10),
    probability: Number(rec.probability ?? 100),
    scan_depth: Number(rec.scan_depth ?? 0),
    sticky: Number(rec.sticky ?? 0),
    cooldown: Number(rec.cooldown ?? 0),
    delay: Number(rec.delay ?? 0),
    selective: Boolean(rec.selective),
    use_regex: Boolean(rec.use_regex),
    case_sensitive: Boolean(rec.case_sensitive),
    unreliable: Boolean(rec.unreliable),
    prompt_slot: String(rec.prompt_slot || 'default'),
  }
}

function splitCsv(val: unknown): string[] {
  if (Array.isArray(val)) return val.map(String).filter(Boolean)
  return String(val || '').split(/[,，]/).map(s => s.trim()).filter(Boolean)
}

async function saveEntry() {
  if (!editing.value || !selectedBookId.value || !String(editing.value.name || '').trim()) return
  saving.value = true
  try {
    const payload: Record<string, unknown> = {
      ...editing.value,
      name: String(editing.value.name).trim(),
      keywords: splitCsv(editing.value.keywords),
      secondary_keys: splitCsv(editing.value.secondary_keys),
      connected_to: splitCsv(editing.value.connected_to),
      visible_to: splitCsv(editing.value.visible_to),
    }
    if (editing.value.id) {
      await lorebookApi.updateEntry(selectedBookId.value, String(editing.value.id), payload as Partial<LoreEntry>)
    } else {
      await lorebookApi.createEntry(selectedBookId.value, payload as Partial<LoreEntry>)
    }
    editing.value = null
    toast.success(t('settingsSaved'))
    await loadEntries()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

async function removeEntry(e: LoreEntry) {
  if (!e.id || !selectedBookId.value) return
  const ok = await toast.confirm({ title: t('delete'), content: e.name, danger: true })
  if (!ok) return
  try {
    await lorebookApi.deleteEntry(selectedBookId.value, e.id)
    toast.success(t('deleted'))
    await loadEntries()
  } catch (err) { toast.error(errorMessage(err)) }
}

function toggleEntrySelect(id?: string) {
  if (!id) return
  if (selectedEntryIds.value.includes(id)) selectedEntryIds.value = selectedEntryIds.value.filter(x => x !== id)
  else selectedEntryIds.value = [...selectedEntryIds.value, id]
}

async function runBatch(action: 'enable' | 'disable' | 'public' | 'secret' | 'delete') {
  if (!selectedEntryIds.value.length || !selectedBookId.value) return
  if (action === 'delete') {
    const ok = await toast.confirm({ title: t('deleteSelected'), content: `${selectedEntryIds.value.length}`, danger: true })
    if (!ok) return
  }
  saving.value = true
  try {
    for (const id of selectedEntryIds.value) {
      const entry = entries.value.find(e => e.id === id)
      if (!entry) continue
      if (action === 'delete') {
        await lorebookApi.deleteEntry(selectedBookId.value, id)
      } else if (action === 'enable' || action === 'disable') {
        await lorebookApi.updateEntry(selectedBookId.value, id, { ...entry, enabled: action === 'enable' })
      } else {
        await lorebookApi.updateEntry(selectedBookId.value, id, { ...entry, visibility: action === 'public' ? 'public' : 'gm' } as Partial<LoreEntry>)
      }
    }
    selectedEntryIds.value = []
    toast.success(t('settingsSaved'))
    await loadEntries()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}

// World CRUD
function openWorldModal(editExisting = false) {
  const cur = worlds.value.find(w => String(w.id || w.world_id) === selectedWorldId.value)
  if (editExisting && cur) {
    worldDraft.value = { id: String(cur.id || cur.world_id), name: String(cur.name || cur.world_name || ''), description: String(cur.description || '') }
  } else {
    worldDraft.value = { name: '', description: '' }
  }
  worldModalOpen.value = true
}

async function saveWorld() {
  if (!worldDraft.value.name.trim()) return
  saving.value = true
  try {
    if (worldDraft.value.id) await lorebookApi.updateWorld(worldDraft.value.id, { name: worldDraft.value.name.trim(), description: worldDraft.value.description })
    else await lorebookApi.createWorld({ name: worldDraft.value.name.trim(), description: worldDraft.value.description })
    worldModalOpen.value = false
    toast.success(t('settingsSaved'))
    await loadWorldsAndBooks()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}

async function cloneCurrentWorld() {
  if (!selectedWorldId.value) return
  try {
    await lorebookApi.cloneWorld(selectedWorldId.value)
    toast.success(t('settingsSaved'))
    await loadWorldsAndBooks()
  } catch (err) { toast.error(errorMessage(err)) }
}

async function deleteCurrentWorld() {
  if (!selectedWorldId.value) return
  const ok = await toast.confirm({ title: t('delete'), content: selectedWorldId.value, danger: true })
  if (!ok) return
  try {
    await lorebookApi.deleteWorld(selectedWorldId.value)
    selectedWorldId.value = ''
    toast.success(t('deleted'))
    await loadWorldsAndBooks()
  } catch (err) { toast.error(errorMessage(err)) }
}

// Book Settings & Bindings
function openBookSettings() {
  const b = currentBook.value as unknown as Record<string, unknown> | null
  if (!b) return
  bookSettingsDraft.value = {
    name: String(b.name || ''),
    enabled: b.enabled !== false,
    scan_depth: Number(b.scan_depth ?? 4),
    token_budget: Number(b.token_budget ?? 2048),
    recursive_scanning: Boolean(b.recursive_scanning),
  }
  bookSettingsOpen.value = true
}

async function saveBookSettings() {
  if (!selectedBookId.value) return
  saving.value = true
  try {
    await lorebookApi.updateBook(selectedBookId.value, bookSettingsDraft.value)
    bookSettingsOpen.value = false
    toast.success(t('settingsSaved'))
    await loadWorldsAndBooks()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}

async function saveBindings() {
  if (!selectedBookId.value) return
  saving.value = true
  try {
    const scopeId = bindingsScope.value === 'global'
      ? ''
      : (bindingsTarget.value.trim() || (bindingsScope.value === 'world' ? selectedWorldId.value : ''))
    await lorebookApi.addBinding(selectedBookId.value, {
      scope_kind: bindingsScope.value,
      scope_id: scopeId,
    })
    bindingsOpen.value = false
    toast.success(t('settingsSaved'))
    await loadWorldsAndBooks()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}

async function createBook() {
  const name = newBookName.value.trim()
  if (!name) return
  saving.value = true
  try {
    const bookId = `book_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`
    await lorebookApi.createBook({
      id: bookId,
      name,
      enabled: true,
    })
    if (selectedWorldId.value) {
      await lorebookApi.addBinding(bookId, {
        scope_kind: 'world',
        scope_id: selectedWorldId.value,
      }).catch(() => {})
    }
    newBookName.value = ''
    createBookOpen.value = false
    selectedBookId.value = bookId
    toast.success(t('settingsSaved'))
    await loadWorldsAndBooks()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}

async function deleteCurrentBook() {
  if (!selectedBookId.value) return
  const b = currentBook.value as unknown as Record<string, unknown> | null
  if (b?.is_primary) {
    toast.error('Primary world lorebook cannot be deleted')
    return
  }
  const ok = await toast.confirm({ title: t('deleteLorebook'), content: String(b?.name || selectedBookId.value), danger: true })
  if (!ok) return
  try {
    await lorebookApi.deleteBook(selectedBookId.value)
    selectedBookId.value = ''
    toast.success(t('deleted'))
    await loadWorldsAndBooks()
  } catch (err) { toast.error(errorMessage(err)) }
}

async function exportCurrentBook() {
  if (!selectedBookId.value) return
  try {
    const res = await lorebookApi.exportBook(selectedBookId.value)
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${selectedBookId.value}.json`
    a.click()
    URL.revokeObjectURL(url)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleImportBookSelect(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  importFile.value = file
  try {
    const raw = JSON.parse(await file.text()) as Record<string, unknown>
    importParsedPayload.value = raw
    const binding = selectedWorldId.value ? { scope_kind: 'world', scope_id: selectedWorldId.value } : undefined
    const preview = await lorebookApi.importPreview({ payload: raw, ...(binding ? { binding } : {}) }).catch(() => null)
    if (preview) {
      importPreviewData.value = preview
      importPreviewOpen.value = true
    } else {
      await lorebookApi.importBook({ payload: raw, ...(binding ? { binding } : {}), duplicate_policy: 'update' })
      toast.success(t('importSuccess'))
      await loadWorldsAndBooks()
    }
  } catch (err) { toast.error(errorMessage(err)) } finally { ;(e.target as HTMLInputElement).value = '' }
}

async function confirmImportBook() {
  if (!importParsedPayload.value) return
  saving.value = true
  try {
    const binding = selectedWorldId.value ? { scope_kind: 'world', scope_id: selectedWorldId.value } : undefined
    await lorebookApi.importBook({
      payload: importParsedPayload.value,
      ...(binding ? { binding } : {}),
      ...(importPreviewData.value?.plan_digest ? { plan_digest: importPreviewData.value.plan_digest } : {}),
      duplicate_policy: 'update',
    })
    importPreviewOpen.value = false
    importFile.value = null
    importParsedPayload.value = null
    toast.success(t('importSuccess'))
    await loadWorldsAndBooks()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}

async function runAiGenerateLore() {
  if (!selectedWorldId.value || !aiGenPrompt.value.trim()) return
  aiGenBusy.value = true
  try {
    await lorebookApi.generateLore(selectedWorldId.value, aiGenPrompt.value.trim(), aiGenCount.value)
    aiGenOpen.value = false
    aiGenPrompt.value = ''
    toast.success(t('loreAiGenerate'))
    await loadEntries()
  } catch (err) { toast.error(errorMessage(err)) } finally { aiGenBusy.value = false }
}

async function runActivationPreview() {
  if (!previewSample.value.trim()) return
  const targetGameKey = String(gamesStore.activeGame?.game_key || gamesStore.games[0]?.game_key || '')
  if (!targetGameKey) {
    toast.error(t('noGameSelected'))
    return
  }
  try {
    const res = await lorebookApi.activationPreview({
      book_id: selectedBookId.value || undefined,
      game_key: targetGameKey,
      action_text: previewSample.value.trim(),
      viewer: { is_gm: previewPerspective.value === 'gm' },
    })
    previewMatches.value = res.matched || res.entries || []
    previewTrace.value = res.trace || []
  } catch (err) { toast.error(errorMessage(err)) }
}

watch(contentLang, () => { selectedWorldId.value = ''; void loadWorldsAndBooks() })
watch(selectedWorldId, () => { void loadWorldsAndBooks() })
watch(selectedBookId, () => { editing.value = null; void loadEntries() })
onMounted(loadWorldsAndBooks)
</script>

<template>
  <DfPageShell eyebrow="WORLD LOREBOOK" :title="t('lorebook')" :subtitle="t('lorebookSubtitle')">
    <input ref="importBookInput" type="file" accept=".json,application/json" class="hidden" @change="handleImportBookSelect" />
    <template #actions>
      <DfButton size="sm" variant="accent-soft" :disabled="!selectedWorldId" @click="aiGenOpen = true"><Sparkles class="h-4 w-4" /><span>{{ t('loreAiGenerate') }}</span></DfButton>
      <DfButton size="sm" variant="outline" @click="createBookOpen = true"><Plus class="h-4 w-4" /><span>{{ t('createLorebook') }}</span></DfButton>
      <DfButton size="sm" variant="outline" @click="importBookInput?.click()"><Upload class="h-4 w-4" /><span>{{ t('import') }}</span></DfButton>
      <DfButton size="sm" variant="outline" :disabled="!selectedBookId" @click="exportCurrentBook"><Download class="h-4 w-4" /><span>{{ t('export') }}</span></DfButton>
      <DfButton size="sm" variant="outline" :disabled="!selectedBookId" @click="previewOpen = true"><FlaskConical class="h-4 w-4 text-[var(--accent-strong)]" /><span>{{ t('activationPreview') }}</span></DfButton>
      <DfButton size="sm" :loading="loading" @click="loadWorldsAndBooks"><RefreshCw class="h-4 w-4" /></DfButton>
      <DfButton size="sm" variant="primary" :disabled="!selectedBookId" @click="startNew"><Plus class="h-4 w-4" /><span>{{ t('addLoreEntry') }}</span></DfButton>
    </template>

    <!-- World & Book Context Bar with Content Language Filter + Active Books Summary -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)] text-xs">
        <span class="font-medium text-[var(--accent-strong)]">
          {{ t('loreBooksActiveCount', { active: enabledBooksCount, total: books.length }) }} · {{ t('loreEntriesCount', { count: entries.length }) }}
        </span>
        <div class="inline-flex items-center gap-2">
          <span class="text-[var(--text-muted)]">{{ t('contentLanguageFilter') }}</span>
          <select v-model="contentLang" class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]">
            <option value="zh">简体中文</option>
            <option value="en">English</option>
            <option value="all">{{ t('all') }}</option>
          </select>
        </div>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
        <div class="space-y-1">
          <div class="flex items-center justify-between">
            <label class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('worldsTitle') }}</label>
            <div class="flex items-center gap-1">
              <button type="button" class="text-[11px] text-[var(--accent-strong)] hover:underline cursor-pointer" @click="openWorldModal(false)"><Plus class="h-3 w-3 inline" /></button>
              <button type="button" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" @click="openWorldModal(true)"><Edit3 class="h-3 w-3 inline" /></button>
              <button type="button" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" @click="cloneCurrentWorld"><Copy class="h-3 w-3 inline" /></button>
              <button type="button" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="deleteCurrentWorld"><Trash2 class="h-3 w-3 inline" /></button>
            </div>
          </div>
          <select v-model="selectedWorldId" class="h-[34px] w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[13px] text-[var(--text-primary)]">
            <option v-for="w in (visibleWorlds.length ? visibleWorlds : worlds)" :key="w.id || w.world_id" :value="w.id || w.world_id">{{ w.name || w.world_name || w.id }}</option>
          </select>
        </div>

        <div class="space-y-1">
          <div class="flex items-center justify-between">
            <label class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('lorebook') }}</label>
            <div class="flex items-center gap-1.5">
              <button type="button" :disabled="!selectedBookId" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer" @click="openBookSettings"><Settings2 class="h-3 w-3 inline" /></button>
              <button type="button" :disabled="!selectedBookId" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer" @click="bindingsOpen = true"><Link2 class="h-3 w-3 inline" /></button>
              <button type="button" :disabled="!selectedBookId" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="deleteCurrentBook"><Trash2 class="h-3 w-3 inline" /></button>
            </div>
          </div>
          <select v-model="selectedBookId" class="h-[34px] w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[13px] text-[var(--text-primary)]">
            <option v-for="b in books" :key="b.id" :value="b.id">{{ b.name }}</option>
          </select>
        </div>

        <div class="space-y-1">
          <label class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('search') }}</label>
          <div class="relative">
            <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
            <input v-model="search" type="search" :placeholder="t('loreEntrySearchPlaceholder')" class="h-[34px] w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-3 text-[13px] text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
          </div>
        </div>
      </div>

      <!-- 10-Type Tabs (Localized + Counts) + Status / Visibility / Trigger Filters -->
      <div class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[var(--border-subtle)]">
        <div class="flex items-center gap-1 overflow-x-auto pb-0.5">
          <button
            v-for="tp in (['all', ...CANONICAL_TYPES] as const)"
            :key="tp"
            type="button"
            class="h-7 px-2.5 rounded-lg text-[11px] font-medium cursor-pointer shrink-0 inline-flex items-center gap-1"
            :class="typeFilter === tp ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
            @click="typeFilter = tp"
          >
            <span>{{ loreTypeLabel(tp, t) }}</span>
            <span v-if="typeCounts[tp]" class="text-[10px] opacity-75 tabular-nums">{{ typeCounts[tp] }}</span>
          </button>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 text-xs">
          <select v-model="statusFilter" class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-[11px]">
            <option value="all">{{ t('all') }}</option>
            <option value="enabled">{{ t('statusEnabled') }}</option>
            <option value="disabled">{{ t('statusDisabled') }}</option>
          </select>
          <select v-model="visibilityFilter" class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-[11px]">
            <option value="all">{{ t('visibilityAll') }}</option>
            <option value="public">{{ t('visibilityPublic') }}</option>
            <option value="gm">{{ t('visibilityGm') }}</option>
            <option value="characters">{{ t('visibilityCharacters') }}</option>
          </select>
          <select v-model="triggerFilter" class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-[11px]">
            <option value="all">{{ t('triggerAll') }}</option>
            <option value="keyword">{{ t('triggerKeyword') }}</option>
            <option value="always">{{ t('triggerAlways') }}</option>
            <option value="hybrid">{{ t('triggerHybrid') }}</option>
            <option value="semantic">{{ t('triggerSemantic') }}</option>
          </select>
        </div>
      </div>

      <!-- 6 Batch Actions Bar -->
      <div v-if="selectedEntryIds.length" class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--accent-soft)]/50 border border-[var(--accent-border)] px-3 py-1.5 text-xs">
        <span class="font-semibold text-[var(--accent-strong)]">{{ selectedEntryIds.length }}</span>
        <div class="flex flex-wrap gap-1.5">
          <DfButton size="xs" variant="outline" @click="runBatch('enable')">{{ t('batchEnable') }}</DfButton>
          <DfButton size="xs" variant="outline" @click="runBatch('disable')">{{ t('batchDisable') }}</DfButton>
          <DfButton size="xs" variant="outline" @click="runBatch('public')">{{ t('batchPublic') }}</DfButton>
          <DfButton size="xs" variant="outline" @click="runBatch('secret')">{{ t('batchSecret') }}</DfButton>
          <DfButton size="xs" variant="danger" @click="runBatch('delete')">{{ t('delete') }}</DfButton>
        </div>
      </div>
    </div>

    <!-- Master-Detail Workbench -->
    <div class="grid grid-cols-1 lg:grid-cols-[minmax(0,1.15fr)_minmax(360px,1fr)] gap-4 items-start">
      <div class="space-y-2">
        <p v-if="!filteredEntries.length" class="rounded-xl border border-dashed border-[var(--border-default)] bg-[var(--bg-surface-1)] py-14 text-center text-xs text-[var(--text-muted)]">
          {{ t('noLoreEntries') }}
        </p>
        <article
          v-for="e in filteredEntries"
          :key="e.id || e.name"
          class="rounded-xl border p-3.5 cursor-pointer transition-colors"
          :class="selectedEntryId === e.id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/45' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--border-default)]'"
          @click="selectedEntryId = e.id || ''; editing = null"
        >
          <div class="flex items-start gap-2.5">
            <input type="checkbox" :checked="Boolean(e.id && selectedEntryIds.includes(e.id))" class="mt-1 accent-[var(--accent)]" @click.stop="toggleEntrySelect(e.id)" />
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-1.5 flex-wrap">
                <strong class="text-[13.5px] font-semibold text-[var(--text-primary)]" :class="e.enabled === false ? 'line-through opacity-55' : ''">{{ e.name }}</strong>
                <span v-if="e.type" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">{{ loreTypeLabel(e.type, t) }}</span>
                <span
                  class="text-[10px] px-1.5 py-0.5 rounded"
                  :class="(e as Record<string, unknown>).visibility === 'gm' ? 'bg-[var(--warning-soft)] text-[var(--warning)]' : 'bg-[var(--accent-soft)]/50 text-[var(--accent-strong)]'"
                >
                  {{ (e as Record<string, unknown>).visibility === 'gm' ? t('visibilityGm') : t('visibilityPublic') }}
                </span>
              </div>
              <p class="text-xs text-[var(--text-secondary)] line-clamp-2 mt-1 leading-relaxed">{{ e.content }}</p>
            </div>
            <div class="flex gap-1 shrink-0" @click.stop>
              <DfButton size="xs" variant="ghost" @click="startEdit(e)"><Edit3 class="h-3.5 w-3.5" /></DfButton>
              <DfButton size="xs" variant="ghost" @click="removeEntry(e)"><Trash2 class="h-3.5 w-3.5 text-[var(--danger)]" /></DfButton>
            </div>
          </div>
        </article>
      </div>

      <!-- Sticky Right Detail / Full Editor with Advanced Settings -->
      <aside class="lg:sticky lg:top-5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
        <template v-if="editing">
          <div class="flex items-center justify-between pb-3 border-b border-[var(--border-subtle)]">
            <h3 class="text-sm font-bold text-[var(--text-primary)]">{{ editing.id ? t('editLoreEntry') : t('newLoreEntry') }}</h3>
            <DfButton size="xs" variant="ghost" @click="editing = null">{{ t('cancel') }}</DfButton>
          </div>
          <div class="space-y-3 text-xs">
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div class="space-y-1"><label class="text-[var(--text-secondary)]">{{ t('name') }}</label><DfInput :model-value="String(editing.name || '')" @update:model-value="editing.name = String($event ?? '')" /></div>
              <div class="space-y-1">
                <label class="text-[var(--text-secondary)]">{{ t('loreFieldType') }}</label>
                <select v-model="editing.type" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
                  <option v-for="tp in CANONICAL_TYPES" :key="tp" :value="tp">{{ loreTypeLabel(tp, t) }}</option>
                </select>
              </div>
            </div>

            <div class="grid grid-cols-2 gap-2.5">
              <div class="space-y-1">
                <label class="text-[var(--text-secondary)]">{{ t('loreFieldTrigger') }}</label>
                <select v-model="editing.trigger_mode" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
                  <option value="keyword">{{ t('triggerKeyword') }}</option>
                  <option value="always">{{ t('triggerAlways') }}</option>
                  <option value="hybrid">{{ t('triggerHybrid') }}</option>
                  <option value="semantic">{{ t('triggerSemantic') }}</option>
                </select>
              </div>
              <div class="space-y-1">
                <label class="text-[var(--text-secondary)]">{{ t('loreFieldVisibility') }}</label>
                <select v-model="editing.visibility" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
                  <option value="public">{{ t('visibilityPublic') }}</option>
                  <option value="gm">{{ t('visibilityGm') }}</option>
                  <option value="characters">{{ t('visibilityCharacters') }}</option>
                </select>
              </div>
            </div>

            <div v-if="editing.visibility === 'characters'" class="space-y-1">
              <label class="text-[var(--text-secondary)]">{{ t('visibilityCharacters') }}</label>
              <DfInput :model-value="String(editing.visible_to || '')" :placeholder="t('loreVisibleToPlaceholder')" @update:model-value="editing.visible_to = String($event ?? '')" />
            </div>

            <div class="space-y-1">
              <label class="text-[var(--text-secondary)]">{{ t('keywords') }}</label>
              <DfInput :model-value="String(editing.keywords || '')" :placeholder="t('keywordsPlaceholder')" @update:model-value="editing.keywords = String($event ?? '')" />
            </div>

            <div class="space-y-1">
              <label class="text-[var(--text-secondary)]">{{ t('content') }}</label>
              <textarea
                :value="String(editing.content || '')"
                rows="6"
                class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-[13px] text-[var(--text-primary)] outline-none"
                @input="editing.content = ($event.target as HTMLTextAreaElement).value"
              />
            </div>

            <!-- Collapsible Advanced Trigger & Scheduling Settings -->
            <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 overflow-hidden">
              <button type="button" class="w-full h-8 px-3 flex items-center justify-between text-xs font-semibold text-[var(--text-secondary)] cursor-pointer" @click="showAdvanced = !showAdvanced">
                <span>{{ t('loreAdvancedSettings') }}</span>
                <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="showAdvanced ? 'rotate-180' : ''" />
              </button>
              <div v-if="showAdvanced" class="p-3 border-t border-[var(--border-subtle)] space-y-2.5">
                <div class="grid grid-cols-3 gap-2">
                  <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldOrder') }}</label><input v-model.number="editing.order" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
                  <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldPriority') }}</label><input v-model.number="editing.priority" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
                  <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldProbability') }}</label><input v-model.number="editing.probability" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
                  <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldScanDepth') }}</label><input v-model.number="editing.scan_depth" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
                  <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldSticky') }}</label><input v-model.number="editing.sticky" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
                  <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldCooldown') }}</label><input v-model.number="editing.cooldown" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
                </div>
                <div class="grid grid-cols-2 gap-2">
                  <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldSecondaryKeys') }}</label><DfInput :model-value="String(editing.secondary_keys || '')" @update:model-value="editing.secondary_keys = String($event ?? '')" /></div>
                  <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldConnectedTo') }}</label><DfInput :model-value="String(editing.connected_to || '')" @update:model-value="editing.connected_to = String($event ?? '')" /></div>
                </div>
                <div class="flex flex-wrap gap-3 pt-1">
                  <label class="inline-flex items-center gap-1.5"><input v-model="editing.selective" type="checkbox" class="accent-[var(--accent)]" />{{ t('loreFlagSelective') }}</label>
                  <label class="inline-flex items-center gap-1.5"><input v-model="editing.use_regex" type="checkbox" class="accent-[var(--accent)]" />{{ t('loreFlagRegex') }}</label>
                  <label class="inline-flex items-center gap-1.5"><input v-model="editing.case_sensitive" type="checkbox" class="accent-[var(--accent)]" />{{ t('loreFlagCaseSensitive') }}</label>
                  <label class="inline-flex items-center gap-1.5"><input v-model="editing.unreliable" type="checkbox" class="accent-[var(--accent)]" />{{ t('loreFlagUnreliable') }}</label>
                </div>
              </div>
            </div>
          </div>
          <div class="flex justify-end gap-2 pt-2 border-t border-[var(--border-subtle)]">
            <DfButton size="sm" variant="ghost" @click="editing = null">{{ t('cancel') }}</DfButton>
            <DfButton size="sm" variant="primary" :loading="saving" @click="saveEntry">{{ t('saveAction') }}</DfButton>
          </div>
        </template>

        <template v-else-if="selectedEntry">
          <div class="flex items-start justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
            <div>
              <span v-if="selectedEntry.type" class="text-[10.5px] px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">{{ loreTypeLabel(selectedEntry.type, t) }}</span>
              <h2 class="text-base font-bold text-[var(--text-primary)] mt-1.5">{{ selectedEntry.name }}</h2>
            </div>
            <DfButton size="xs" variant="primary" @click="startEdit(selectedEntry)"><Edit3 class="h-3.5 w-3.5" /><span>{{ t('edit') }}</span></DfButton>
          </div>
          <p class="text-[13px] text-[var(--text-secondary)] leading-relaxed whitespace-pre-wrap max-h-[48vh] overflow-y-auto">
            {{ selectedEntry.content || t('noContent') }}
          </p>
          <div v-if="selectedEntry.keywords" class="pt-3 border-t border-[var(--border-subtle)] text-xs text-[var(--text-muted)]">
            <strong class="text-[var(--text-secondary)]">{{ t('keywords') }}: </strong>
            {{ Array.isArray(selectedEntry.keywords) ? selectedEntry.keywords.join(', ') : selectedEntry.keywords }}
          </div>
          <div v-if="books.length > 1 && selectedEntry.id" class="pt-3 border-t border-[var(--border-subtle)] flex items-center gap-2 text-xs">
            <span class="text-[var(--text-muted)] shrink-0">{{ t('loreMoveEntry') }}:</span>
            <select
              class="h-7 flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs"
              @change="async (ev) => { const targetId = (ev.target as HTMLSelectElement).value; if (!targetId || targetId === selectedBookId || !selectedEntry?.id) return; await lorebookApi.moveEntry(selectedBookId, selectedEntry.id, targetId); toast.success(t('saved')); await loadEntries() }"
            >
              <option value="">—</option>
              <option v-for="b in books.filter(item => item.id !== selectedBookId)" :key="b.id" :value="b.id">{{ b.name }}</option>
            </select>
          </div>
        </template>

        <div v-else class="py-12 text-center space-y-2 text-[var(--text-muted)]">
          <BookOpen class="h-7 w-7 mx-auto opacity-60" />
          <p class="text-xs">{{ t('loreEntry') }}</p>
        </div>
      </aside>
    </div>

    <!-- Modals: World CRUD, Book Create/Settings/Bindings, AI Generate, Inspector, Import Preview -->
    <DfModal :open="worldModalOpen" :title="t('worldsTitle')" width="max-w-md" @close="worldModalOpen = false">
      <div class="space-y-3">
        <div class="space-y-1"><label class="text-xs">{{ t('name') }}</label><DfInput v-model="worldDraft.name" /></div>
        <div class="space-y-1"><label class="text-xs">{{ t('content') }}</label><textarea v-model="worldDraft.description" rows="4" class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 text-xs" /></div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="worldModalOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" @click="saveWorld">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <DfModal :open="createBookOpen" :title="t('createLorebook')" width="max-w-sm" @close="createBookOpen = false">
      <div class="space-y-2"><label class="text-xs font-semibold">{{ t('name') }}</label><DfInput v-model="newBookName" /></div>
      <template #footer>
        <DfButton variant="ghost" @click="createBookOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" :disabled="!newBookName.trim()" @click="createBook">{{ t('create') }}</DfButton>
      </template>
    </DfModal>

    <DfModal :open="bookSettingsOpen" :title="t('settings')" width="max-w-md" @close="bookSettingsOpen = false">
      <div class="space-y-3 text-xs">
        <div class="space-y-1"><label>{{ t('name') }}</label><DfInput v-model="bookSettingsDraft.name" /></div>
        <div class="flex items-center justify-between"><span>{{ t('statusEnabled') }}</span><DfSwitch v-model="bookSettingsDraft.enabled" /></div>
        <div class="flex items-center justify-between"><span>{{ t('loreRecursiveScanning') }}</span><DfSwitch v-model="bookSettingsDraft.recursive_scanning" /></div>
        <div class="grid grid-cols-2 gap-3">
          <div><label>{{ t('loreFieldScanDepth') }}</label><input v-model.number="bookSettingsDraft.scan_depth" type="number" class="h-8 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 font-mono" /></div>
          <div><label>{{ t('loreTokenBudget') }}</label><input v-model.number="bookSettingsDraft.token_budget" type="number" class="h-8 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 font-mono" /></div>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="bookSettingsOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" @click="saveBookSettings">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <DfModal :open="bindingsOpen" :title="t('loreBindingsTitle')" width="max-w-sm" @close="bindingsOpen = false">
      <div class="space-y-3 text-xs">
        <select v-model="bindingsScope" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2">
          <option value="world">{{ t('loreScopeWorld') }}</option>
          <option value="game">{{ t('loreScopeGame') }}</option>
          <option value="character">{{ t('loreScopeCharacter') }}</option>
          <option value="global">{{ t('loreScopeGlobal') }}</option>
        </select>
        <DfInput v-if="bindingsScope !== 'global'" v-model="bindingsTarget" :placeholder="t('loreTargetIdPlaceholder')" />
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="bindingsOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" @click="saveBindings">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <DfModal :open="aiGenOpen" :title="t('loreAiGenerate')" width="max-w-md" @close="aiGenOpen = false">
      <div class="space-y-3 text-xs">
        <textarea v-model="aiGenPrompt" rows="4" :placeholder="t('openingPromptPlaceholder')" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 outline-none" />
        <div class="flex items-center gap-2">
          <span>{{ t('loreGenerateCount') }}</span>
          <input v-model.number="aiGenCount" type="number" min="1" max="10" class="h-8 w-20 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 font-mono" />
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="aiGenOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="aiGenBusy" :disabled="!aiGenPrompt.trim()" @click="runAiGenerateLore"><Sparkles class="h-3.5 w-3.5" /><span>{{ t('loreAiGenerate') }}</span></DfButton>
      </template>
    </DfModal>

    <DfModal :open="previewOpen" :title="t('lorePerspectiveTitle')" width="max-w-xl" @close="previewOpen = false">
      <div class="space-y-3">
        <div class="flex items-center gap-2 text-xs">
          <Globe class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <button v-for="p in (['gm', 'party', 'character'] as const)" :key="p" type="button" class="h-7 px-2.5 rounded-lg border cursor-pointer" :class="previewPerspective === p ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="previewPerspective = p">{{ p === 'gm' ? t('perspectiveGm') : p === 'party' ? t('perspectiveParty') : t('perspectiveCharacter') }}</button>
        </div>
        <textarea v-model="previewSample" rows="4" :placeholder="t('activationPreviewPlaceholder')" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs outline-none" />
        <div v-if="previewMatches.length" class="space-y-1.5 max-h-48 overflow-y-auto">
          <div v-for="(m, i) in previewMatches" :key="i" class="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3 py-2 text-xs">
            <strong class="text-[var(--accent-strong)]">{{ m.name || m.title || m.id }}</strong>
            <span v-if="m.reason" class="block text-[11px] text-[var(--text-secondary)] mt-0.5">{{ m.reason }}</span>
          </div>
        </div>
        <div v-if="previewTrace.length" class="rounded-lg bg-[var(--bg-surface-2)] p-2.5 text-[11px] font-mono text-[var(--text-muted)] max-h-32 overflow-y-auto">
          <div v-for="(tr, i) in previewTrace" :key="i">{{ JSON.stringify(tr) }}</div>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="previewOpen = false">{{ t('close') }}</DfButton>
        <DfButton variant="primary" :disabled="!previewSample.trim()" @click="runActivationPreview">{{ t('activationPreview') }}</DfButton>
      </template>
    </DfModal>

    <DfModal :open="importPreviewOpen" :title="t('loreImportPreview')" width="max-w-lg" @close="importPreviewOpen = false">
      <div class="space-y-2 text-xs">
        <p class="font-semibold text-[var(--text-primary)]">{{ importPreviewData?.name || importFile?.name }}</p>
        <p class="text-[var(--text-muted)]">{{ t('loreEntriesCount', { count: importPreviewData?.entries?.length || 0 }) }}</p>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="importPreviewOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" @click="confirmImportBook">{{ t('import') }}</DfButton>
      </template>
    </DfModal>
  </DfPageShell>
</template>
