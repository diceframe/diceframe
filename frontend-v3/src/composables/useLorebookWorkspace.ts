import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { lorebookApi } from '@/api/modules/lorebook'
import { errorMessage } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import type { LoreEntry, LorebookCard, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { normalizeLoreType } from '@/lib/ruleDisplay'
import { useGamesStore } from '@/stores/useGamesStore'
import { useToastStore } from '@/stores/useToastStore'

export const LORE_CANONICAL_TYPES = ['world', 'npc', 'location', 'faction', 'item', 'event', 'rule', 'concept', 'custom'] as const

function splitCsv(val: unknown): string[] {
  if (Array.isArray(val)) return val.map(String).filter(Boolean)
  return String(val || '').split(/[,，]/).map(s => s.trim()).filter(Boolean)
}

export function useLorebookWorkspace() {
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

  // Modal state
  const worldModalOpen = ref(false)
  const worldDraft = ref<{ id?: string; name: string; description: string }>({ name: '', description: '' })
  const createBookOpen = ref(false)
  const newBookName = ref('')
  const bookSettingsOpen = ref(false)
  const bookSettingsDraft = ref({ name: '', enabled: true, scan_depth: 4, token_budget: 2048, recursive_scanning: false })
  const bindingsOpen = ref(false)
  const bindingsScope = ref<'world' | 'game' | 'character' | 'global'>('world')
  const bindingsTarget = ref('')
  const aiGenOpen = ref(false)
  const aiGenPrompt = ref('')
  const aiGenCount = ref(4)
  const aiGenBusy = ref(false)
  const previewOpen = ref(false)
  const previewPerspective = ref<'gm' | 'party' | 'character'>('gm')
  const previewSample = ref('')
  const previewMatches = ref<Array<Record<string, unknown>>>([])
  const previewTrace = ref<Array<Record<string, unknown>>>([])
  const importPreviewOpen = ref(false)
  const importFile = ref<File | null>(null)
  const importParsedPayload = ref<Record<string, unknown> | null>(null)
  const importPreviewData = ref<{ name?: string; entries?: LoreEntry[]; plan_digest?: string } | null>(null)

  const visibleWorlds = computed(() => {
    if (contentLang.value === 'all') return worlds.value
    return worlds.value.filter(w => {
      const lang = String(w.language || '').toLowerCase()
      if (!lang) return true
      return contentLang.value === 'zh' ? lang.startsWith('zh') : lang.startsWith('en')
    })
  })

  const enabledBooksCount = computed(
    () => books.value.filter(b => (b as unknown as Record<string, unknown>).enabled !== false).length,
  )

  const typeCounts = computed<Record<string, number>>(() => {
    const counts: Record<string, number> = { all: entries.value.length }
    for (const tp of LORE_CANONICAL_TYPES) counts[tp] = 0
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

  let loadSeq = 0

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

  async function loadBooksForWorld() {
    const seq = ++loadSeq
    const bRes = await lorebookApi.books(selectedWorldId.value || undefined)
    if (seq !== loadSeq) return
    books.value = bRes.books || bRes.lorebooks || []
    selectedBookId.value = books.value.some(b => b.id === selectedBookId.value)
      ? selectedBookId.value
      : (books.value[0]?.id || '')
    await loadEntries()
  }

  async function loadWorldsAndBooks() {
    const seq = ++loadSeq
    loading.value = true
    try {
      const wRes = await lorebookApi.worlds()
      if (seq !== loadSeq) return
      worlds.value = wRes.templates || wRes.worlds || []
      const queryWorld = String(route.query.world || gamesStore.activeGame?.world_id || '')
      const pool = visibleWorlds.value.length ? visibleWorlds.value : worlds.value
      if (!selectedWorldId.value || !pool.some(w => String(w.id || w.world_id) === selectedWorldId.value)) {
        const preferred = queryWorld && pool.find(w => String(w.id || w.world_id) === queryWorld)
        selectedWorldId.value = preferred
          ? String(preferred.id || preferred.world_id)
          : String(pool[0]?.id || pool[0]?.world_id || '')
      }
      await loadBooksForWorld()
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      if (seq === loadSeq) loading.value = false
    }
  }

  function startNew() {
    showAdvanced.value = false
    editing.value = {
      name: '', type: 'world', content: '', keywords: '', enabled: true,
      trigger_mode: 'keyword', visibility: 'public', tier: 'normal',
      order: 100, priority: 10, probability: 100, scan_depth: 0, sticky: 0, cooldown: 0, delay: 0,
      selective: false, secondary_keys: '', use_regex: false, case_sensitive: false,
      connected_to: '', unreliable: false, prompt_slot: 'default',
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

  async function moveSelectedEntry(targetBookId: string) {
    if (!targetBookId || targetBookId === selectedBookId.value || !selectedEntry.value?.id) return
    try {
      await lorebookApi.moveEntry(selectedBookId.value, selectedEntry.value.id, targetBookId)
      toast.success(t('saved'))
      await loadEntries()
    } catch (err) { toast.error(errorMessage(err)) }
  }

  function toggleEntrySelect(id?: string) {
    if (!id) return
    selectedEntryIds.value = selectedEntryIds.value.includes(id)
      ? selectedEntryIds.value.filter(x => x !== id)
      : [...selectedEntryIds.value, id]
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

  function openWorldModal(editExisting = false) {
    const cur = worlds.value.find(w => String(w.id || w.world_id) === selectedWorldId.value)
    worldDraft.value = editExisting && cur
      ? { id: String(cur.id || cur.world_id), name: String(cur.name || cur.world_name || ''), description: String(cur.description || '') }
      : { name: '', description: '' }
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
      await lorebookApi.addBinding(selectedBookId.value, { scope_kind: bindingsScope.value, scope_id: scopeId })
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
      await lorebookApi.createBook({ id: bookId, name, enabled: true })
      if (selectedWorldId.value) {
        try {
          await lorebookApi.addBinding(bookId, { scope_kind: 'world', scope_id: selectedWorldId.value })
        } catch (bindErr) {
          toast.warning(errorMessage(bindErr))
        }
      }
      newBookName.value = ''
      createBookOpen.value = false
      selectedBookId.value = bookId
      toast.success(t('settingsSaved'))
      await loadBooksForWorld()
    } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
  }

  async function deleteCurrentBook() {
    if (!selectedBookId.value) return
    const b = currentBook.value as unknown as Record<string, unknown> | null
    if (b?.is_primary || b?.primary) {
      toast.error(t('primaryLorebookDeleteForbidden'))
      return
    }
    const ok = await toast.confirm({ title: t('deleteLorebook'), content: String(b?.name || selectedBookId.value), danger: true })
    if (!ok) return
    try {
      await lorebookApi.deleteBook(selectedBookId.value)
      selectedBookId.value = ''
      toast.success(t('deleted'))
      await loadBooksForWorld()
    } catch (err) { toast.error(errorMessage(err)) }
  }

  async function exportCurrentBook() {
    if (!selectedBookId.value) return
    try {
      const res = await lorebookApi.exportBook(selectedBookId.value)
      await downloadResponse(res, `${selectedBookId.value}.json`)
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
      importPreviewData.value = await lorebookApi.importPreview({ payload: raw, ...(binding ? { binding } : {}) })
      importPreviewOpen.value = true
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
  watch(selectedWorldId, () => { void loadBooksForWorld() })
  watch(selectedBookId, () => { editing.value = null; void loadEntries() })
  onMounted(loadWorldsAndBooks)

  return {
    worlds, books, entries, contentLang, selectedWorldId, selectedBookId, selectedEntryId,
    search, typeFilter, statusFilter, visibilityFilter, triggerFilter, selectedEntryIds,
    loading, saving, editing, showAdvanced,
    worldModalOpen, worldDraft, createBookOpen, newBookName,
    bookSettingsOpen, bookSettingsDraft, bindingsOpen, bindingsScope, bindingsTarget,
    aiGenOpen, aiGenPrompt, aiGenCount, aiGenBusy,
    previewOpen, previewPerspective, previewSample, previewMatches, previewTrace,
    importPreviewOpen, importFile, importPreviewData,
    visibleWorlds, enabledBooksCount, typeCounts, currentBook, selectedEntry, filteredEntries,
    loadWorldsAndBooks, loadEntries, startNew, startEdit, saveEntry, removeEntry, moveSelectedEntry,
    toggleEntrySelect, runBatch, openWorldModal, saveWorld, cloneCurrentWorld, deleteCurrentWorld,
    openBookSettings, saveBookSettings, saveBindings, createBook, deleteCurrentBook,
    exportCurrentBook, handleImportBookSelect, confirmImportBook, runAiGenerateLore, runActivationPreview,
  }
}
