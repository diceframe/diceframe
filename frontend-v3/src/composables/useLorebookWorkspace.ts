import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { gamesApi } from '@/api/modules/games'
import { lorebookApi } from '@/api/modules/lorebook'
import { errorMessage, peekApiCache } from '@/api/client'
import type { LoreEntry, LorebookCard, PlayerSeat, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { normalizeLoreType } from '@/lib/ruleDisplay'
import { useGamesStore } from '@/stores/useGamesStore'
import { useToastStore } from '@/stores/useToastStore'
import { extractSpoilerDraftFields, mergeSpoilerIntoExtensions } from '@/pages/lorebook/loreSpoilerHelpers'
import { isDraftDirty, isWorldReadOnly, serializeDraft } from '@/pages/lorebook/lorebookHelpers'
import { useLorebookActions } from '@/pages/lorebook/useLorebookActions'
import { useUnsavedGuard } from './useUnsavedGuard'

export const LORE_CANONICAL_TYPES = ['world', 'npc', 'location', 'faction', 'item', 'event', 'rule', 'concept', 'custom'] as const

function splitCsv(val: unknown): string[] {
  if (Array.isArray(val)) return val.map(String).filter(Boolean)
  return String(val || '').split(/[,，]/).map(s => s.trim()).filter(Boolean)
}

function resolveEntryVisibility(rec: Record<string, unknown>): 'public' | 'gm' | 'characters' {
  if (Array.isArray(rec.visible_to)) {
    const list = rec.visible_to.map(String).filter(Boolean)
    if (list.includes('*')) return 'public'
    if (list.length === 0) return 'gm'
    return 'characters'
  }
  const vis = String(rec.visibility || 'public')
  if (vis === 'gm' || vis === 'characters') return vis
  return 'public'
}

export function useLorebookWorkspace() {
  const route = useRoute()
  const { locale, t } = useAppLocale()
  const gamesStore = useGamesStore()
  const toast = useToastStore()

  const cachedWorlds = peekApiCache<{ templates?: WorldSummary[]; worlds?: WorldSummary[] }>('/worlds')
  const worlds = ref<WorldSummary[]>(cachedWorlds?.templates || cachedWorlds?.worlds || [])
  const books = ref<LorebookCard[]>([])
  const entries = ref<LoreEntry[]>([])
  const characters = ref<PlayerSeat[]>([])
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

  const loading = ref(true)
  const loaded = ref(false)
  const loadError = ref('')
  const saving = ref(false)
  const editing = ref<Record<string, unknown> | null>(null)
  const editingBookId = ref('')
  const initialDraftSnapshot = ref('')
  const showAdvanced = ref(false)
  const recoveryOpen = ref(false)
  const batchMoveOpen = ref(false)
  const batchMoveTarget = ref('')
  const previewOpen = ref(false)

  const activeGameKey = computed(() => String(gamesStore.activeGame?.game_key || gamesStore.games[0]?.game_key || ''))
  const visibleWorlds = computed(() => {
    if (contentLang.value === 'all') return worlds.value
    return worlds.value.filter(w => {
      const lang = String(w.language || '').toLowerCase()
      if (!lang) return true
      return contentLang.value === 'zh' ? lang.startsWith('zh') : lang.startsWith('en')
    })
  })
  const currentWorld = computed(() =>
    worlds.value.find(w => String(w.id || w.world_id) === selectedWorldId.value) || null,
  )
  const currentWorldReadOnly = computed(() => isWorldReadOnly(currentWorld.value))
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
  const entryDirty = computed(() => isDraftDirty(editing.value, initialDraftSnapshot.value))
  const otherBooks = computed(() => books.value.filter(b => b.id !== selectedBookId.value))

  const filteredEntries = computed(() => {
    const q = search.value.trim().toLowerCase()
    return entries.value.filter(e => {
      const rec = e as Record<string, unknown>
      if (typeFilter.value !== 'all' && normalizeLoreType(e.type) !== typeFilter.value) return false
      if (statusFilter.value === 'enabled' && e.enabled === false) return false
      if (statusFilter.value === 'disabled' && e.enabled !== false) return false
      const vis = resolveEntryVisibility(rec)
      if (visibilityFilter.value !== 'all' && vis !== visibilityFilter.value) return false
      const trig = String(rec.trigger_mode || (rec.constant ? 'always' : 'keyword'))
      if (triggerFilter.value !== 'all' && trig !== triggerFilter.value) return false
      if (!q) return true
      const kw = Array.isArray(e.keywords) ? e.keywords.join(' ') : String(e.keywords || '')
      return `${e.name} ${e.content} ${kw}`.toLowerCase().includes(q)
    })
  })

  const filteredEntryIds = computed(() => filteredEntries.value.map(e => e.id).filter((id): id is string => Boolean(id)))
  const allFilteredSelected = computed(() =>
    filteredEntryIds.value.length > 0 && filteredEntryIds.value.every(id => selectedEntryIds.value.includes(id)),
  )

  let loadSeq = 0
  let booksSeq = 0
  let entriesSeq = 0

  const unsavedGuard = useUnsavedGuard({
    isDirty: entryDirty,
    discard: () => {
      editing.value = null
      editingBookId.value = ''
      initialDraftSnapshot.value = ''
    },
    title: () => t('loreUnsavedTitle'),
    content: () => t('loreUnsavedConfirm'),
    discardText: () => t('confirm'),
    cancelText: () => t('cancel'),
    routeUpdate: (to, from) => to.query.world !== from.query.world,
  })

  async function confirmDiscardUnsaved(): Promise<boolean> {
    return unsavedGuard.confirmLeave({ reason: 'custom' })
  }

  async function loadCharacters() {
    if (!activeGameKey.value) {
      characters.value = []
      return
    }
    try {
      const res = await gamesApi.characters(activeGameKey.value)
      characters.value = res.players || []
    } catch {
      characters.value = []
    }
  }

  async function loadEntries() {
    const seq = ++entriesSeq
    const bookId = selectedBookId.value
    selectedEntryIds.value = []
    if (!bookId) {
      entries.value = []
      return
    }
    try {
      const res = await lorebookApi.entries(bookId)
      if (seq !== entriesSeq || bookId !== selectedBookId.value) return
      entries.value = res.entries || []
      if (!entries.value.some(e => e.id === selectedEntryId.value)) {
        selectedEntryId.value = entries.value[0]?.id || ''
      }
    } catch (err) {
      if (seq === entriesSeq) toast.error(errorMessage(err))
    }
  }

  async function loadBooksForWorld() {
    const seq = ++booksSeq
    const worldId = selectedWorldId.value
    const bRes = await lorebookApi.books(worldId || undefined)
    if (seq !== booksSeq || worldId !== selectedWorldId.value) return
    books.value = bRes.books || bRes.lorebooks || []
    selectedBookId.value = books.value.some(b => b.id === selectedBookId.value)
      ? selectedBookId.value
      : (books.value[0]?.id || '')
    await loadEntries()
  }

  async function loadWorldsAndBooks() {
    const seq = ++loadSeq
    loading.value = true
    loadError.value = ''
    try {
      if (!gamesStore.games.length) {
        await gamesStore.load().catch(() => undefined)
      }
      const [wRes] = await Promise.all([lorebookApi.worlds(), loadCharacters()])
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
      if (seq !== loadSeq) return
      await loadBooksForWorld()
      if (seq === loadSeq) loaded.value = true
    } catch (err) {
      if (seq === loadSeq) loadError.value = errorMessage(err)
      toast.error(errorMessage(err))
    } finally {
      if (seq === loadSeq) loading.value = false
    }
  }

  const actions = useLorebookActions({
    selectedWorldId,
    selectedBookId,
    currentWorld,
    currentWorldReadOnly,
    currentBook,
    saving,
    locale,
    t,
    toast,
    loadWorldsAndBooks,
    loadBooksForWorld,
    loadEntries,
    loadCharacters,
  })

  async function selectEntry(entryId: string) {
    if (editing.value && !(await confirmDiscardUnsaved())) return
    editing.value = null
    editingBookId.value = ''
    initialDraftSnapshot.value = ''
    selectedEntryId.value = entryId
  }

  async function selectWorldSafe(nextWorldId: string) {
    if (nextWorldId === selectedWorldId.value) return
    if (!(await confirmDiscardUnsaved())) return
    editing.value = null
    editingBookId.value = ''
    initialDraftSnapshot.value = ''
    selectedWorldId.value = nextWorldId
    try {
      await loadBooksForWorld()
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function selectBookSafe(nextBookId: string) {
    if (nextBookId === selectedBookId.value) return
    if (!(await confirmDiscardUnsaved())) return
    editing.value = null
    editingBookId.value = ''
    initialDraftSnapshot.value = ''
    selectedBookId.value = nextBookId
    await loadEntries()
  }

  async function startNew() {
    if (!(await confirmDiscardUnsaved())) return
    showAdvanced.value = false
    const draft: Record<string, unknown> = {
      name: '', type: 'world', content: '', keywords: '', enabled: true,
      trigger_mode: 'keyword', visibility: 'public', tier: 'normal',
      order: 100, priority: 10, probability: 100, scan_depth: 0, sticky: 0, cooldown: 0, delay: 0,
      selective: false, secondary_keys: '', use_regex: false, case_sensitive: false,
      connected_to: '', unreliable: false, prompt_slot: 'default',
    }
    editing.value = draft
    editingBookId.value = selectedBookId.value
    initialDraftSnapshot.value = serializeDraft(draft)
  }

  async function startEdit(e: LoreEntry) {
    if (!(await confirmDiscardUnsaved())) return
    showAdvanced.value = false
    const rec = e as Record<string, unknown>
    const draft: Record<string, unknown> = {
      ...rec,
      keywords: Array.isArray(e.keywords) ? e.keywords.join(', ') : String(e.keywords || ''),
      secondary_keys: Array.isArray(rec.secondary_keys) ? rec.secondary_keys.join(', ') : String(rec.secondary_keys || ''),
      connected_to: Array.isArray(rec.connected_to) ? rec.connected_to.join(', ') : String(rec.connected_to || ''),
      visible_to: Array.isArray(rec.visible_to) ? rec.visible_to.filter(v => String(v) !== '*').join(', ') : String(rec.visible_to || ''),
      trigger_mode: String(rec.trigger_mode || 'keyword'),
      visibility: resolveEntryVisibility(rec),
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
      ...extractSpoilerDraftFields(rec),
    }
    editing.value = draft
    editingBookId.value = selectedBookId.value
    initialDraftSnapshot.value = serializeDraft(draft)
  }

  async function cancelEdit() {
    if (!(await confirmDiscardUnsaved())) return
    editing.value = null
    editingBookId.value = ''
    initialDraftSnapshot.value = ''
  }

  async function saveEntry() {
    if (!editing.value || !selectedBookId.value || !String(editing.value.name || '').trim()) return
    const targetBookId = editingBookId.value || selectedBookId.value
    // The draft is bound to the book it was opened in; never let a later
    // selection (e.g. a language switch) redirect the write to another book.
    if (targetBookId !== selectedBookId.value) {
      toast.error(t('requestFailed'))
      return
    }
    saving.value = true
    try {
      const vis = String(editing.value.visibility || 'public')
      const resolvedVisibleTo = vis === 'public'
        ? ['*']
        : vis === 'gm'
          ? []
          : splitCsv(editing.value.visible_to)
      const payload: Record<string, unknown> = {
        ...editing.value,
        name: String(editing.value.name).trim(),
        keywords: splitCsv(editing.value.keywords),
        secondary_keys: splitCsv(editing.value.secondary_keys),
        connected_to: splitCsv(editing.value.connected_to),
        visibility: vis,
        visible_to: resolvedVisibleTo,
        extensions_json: mergeSpoilerIntoExtensions(editing.value),
      }
      if (editing.value.id) {
        await lorebookApi.updateEntry(targetBookId, String(editing.value.id), payload as Partial<LoreEntry>)
      } else {
        await lorebookApi.createEntry(targetBookId, payload as Partial<LoreEntry>)
      }
      editing.value = null
      editingBookId.value = ''
      initialDraftSnapshot.value = ''
      toast.success(t('saved'))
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

  function toggleSelectAllFiltered() {
    if (allFilteredSelected.value) {
      const removeSet = new Set(filteredEntryIds.value)
      selectedEntryIds.value = selectedEntryIds.value.filter(id => !removeSet.has(id))
    } else {
      selectedEntryIds.value = Array.from(new Set([...selectedEntryIds.value, ...filteredEntryIds.value]))
    }
  }

  async function runBatch(action: 'enable' | 'disable' | 'public' | 'secret' | 'delete') {
    if (!selectedEntryIds.value.length || !selectedBookId.value) return
    if (action === 'delete') {
      const ok = await toast.confirm({ title: t('deleteSelected'), content: `${selectedEntryIds.value.length}`, danger: true })
      if (!ok) return
    }
    saving.value = true
    const affected = selectedEntryIds.value.length
    try {
      for (const id of selectedEntryIds.value) {
        const entry = entries.value.find(e => e.id === id)
        if (!entry) continue
        if (action === 'delete') {
          await lorebookApi.deleteEntry(selectedBookId.value, id)
        } else if (action === 'enable' || action === 'disable') {
          await lorebookApi.updateEntry(selectedBookId.value, id, { ...entry, enabled: action === 'enable' })
        } else {
          const isPub = action === 'public'
          await lorebookApi.updateEntry(selectedBookId.value, id, {
            ...entry,
            visibility: isPub ? 'public' : 'gm',
            visible_to: isPub ? ['*'] : [],
          } as Partial<LoreEntry>)
        }
      }
      selectedEntryIds.value = []
      const doneKey = action === 'delete'
        ? 'loreBulkDeletedDone'
        : action === 'enable'
          ? 'loreBulkEnabledDone'
          : action === 'disable'
            ? 'loreBulkDisabledDone'
            : 'loreBulkVisibilityDone'
      toast.success(t(doneKey, { count: affected }))
      await loadEntries()
    } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
  }

  async function runBatchMove() {
    if (!selectedEntryIds.value.length || !selectedBookId.value || !batchMoveTarget.value) return
    if (batchMoveTarget.value === selectedBookId.value) return
    saving.value = true
    try {
      for (const id of selectedEntryIds.value) {
        await lorebookApi.moveEntry(selectedBookId.value, id, batchMoveTarget.value)
      }
      selectedEntryIds.value = []
      batchMoveTarget.value = ''
      batchMoveOpen.value = false
      toast.success(t('loreBatchMoveDone'))
      await loadEntries()
    } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
  }

  let langSwitchSeq = 0
  let revertingLanguage = false
  watch(contentLang, async (next, prev) => {
    if (next === prev) return
    if (revertingLanguage) {
      revertingLanguage = false
      return
    }
    const seq = ++langSwitchSeq
    if (editing.value) {
      const ok = await confirmDiscardUnsaved()
      if (seq !== langSwitchSeq) return
      if (!ok) {
        revertingLanguage = true
        contentLang.value = prev
        return
      }
    }
    editing.value = null
    editingBookId.value = ''
    initialDraftSnapshot.value = ''
    selectedWorldId.value = ''
    void loadWorldsAndBooks()
  })
  onMounted(() => {
    void loadWorldsAndBooks()
  })

  return {
    worlds, books, entries, characters, contentLang, selectedWorldId, selectedBookId, selectedEntryId,
    search, typeFilter, statusFilter, visibilityFilter, triggerFilter, selectedEntryIds,
    loading, loaded, loadError, saving, editing, showAdvanced, entryDirty,
    recoveryOpen, batchMoveOpen, batchMoveTarget, previewOpen,
    ...actions,
    activeGameKey, games: computed(() => gamesStore.games),
    visibleWorlds, currentWorld, currentWorldReadOnly, enabledBooksCount, typeCounts,
    currentBook, otherBooks, selectedEntry, filteredEntries, allFilteredSelected,
    confirmDiscardUnsaved, loadWorldsAndBooks, loadEntries, selectEntry, selectWorldSafe, selectBookSafe,
    startNew, startEdit, cancelEdit, saveEntry, removeEntry, moveSelectedEntry,
    toggleEntrySelect, toggleSelectAllFiltered, runBatch, runBatchMove,
  }
}
