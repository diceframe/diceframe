import { ref, type ComputedRef, type Ref } from 'vue'
import { errorMessage } from '@/api/client'
import { lorebookApi, type LoreBindingItem, type LoreImportPreviewResponse } from '@/api/modules/lorebook'
import { downloadResponse } from '@/lib/browser'
import type { LorebookCard, WorldSummary } from '@/api/types'
import type { LoreImportChoice } from './LorebookImportModal.vue'

export interface LorebookActionsDeps {
  selectedWorldId: Ref<string>
  selectedBookId: Ref<string>
  currentWorld: ComputedRef<WorldSummary | null>
  currentWorldReadOnly: ComputedRef<boolean>
  currentBook: ComputedRef<LorebookCard | null>
  saving: Ref<boolean>
  locale?: Ref<string>
  t: (key: string, params?: Record<string, unknown>) => string
  toast: {
    success: (msg: string) => void
    error: (msg: string) => void
    warning: (msg: string) => void
    confirm: (opts: { title: string; content: string; danger?: boolean }) => Promise<boolean>
  }
  loadWorldsAndBooks: () => Promise<void>
  loadBooksForWorld: () => Promise<void>
  loadEntries: () => Promise<void>
  loadCharacters: () => Promise<void>
}

export function useLorebookActions(deps: LorebookActionsDeps) {
  const worldModalOpen = ref(false)
  const worldDraft = ref<{ id?: string; name: string; description: string }>({ name: '', description: '' })
  const createBookOpen = ref(false)
  const newBookName = ref('')
  const bookSettingsOpen = ref(false)
  const bookSettingsDraft = ref({ name: '', enabled: true, scan_depth: 4, token_budget: 2048, recursive_scanning: false })
  const bindingsOpen = ref(false)
  const bindingsLoading = ref(false)
  const bookBindings = ref<LoreBindingItem[]>([])
  const aiGenOpen = ref(false)
  const aiGenPrompt = ref('')
  const aiGenCount = ref(4)
  const aiGenBusy = ref(false)
  const importPreviewOpen = ref(false)
  const importFile = ref<File | null>(null)
  const importParsedPayload = ref<Record<string, unknown> | null>(null)
  const importPreviewData = ref<LoreImportPreviewResponse | null>(null)

  async function cloneCurrentWorld() {
    if (!deps.selectedWorldId.value) return
    deps.saving.value = true
    try {
      const res = await lorebookApi.cloneWorld(deps.selectedWorldId.value)
      const clonedId = String(res.world_id || res.world?.id || res.world?.world_id || '')
      deps.toast.success(deps.t('loreWorldCloned'))
      await deps.loadWorldsAndBooks()
      if (clonedId) {
        deps.selectedWorldId.value = clonedId
        await deps.loadBooksForWorld()
      }
    } catch (err) { deps.toast.error(errorMessage(err)) } finally { deps.saving.value = false }
  }

  async function openWorldModal(editExisting = false) {
    if (editExisting && deps.currentWorldReadOnly.value) {
      const ok = await deps.toast.confirm({
        title: deps.t('loreReadonlyWorldTitle'),
        content: deps.t('loreReadonlyWorldClonePrompt'),
      })
      if (ok) await cloneCurrentWorld()
      return
    }
    const cur = deps.currentWorld.value
    worldDraft.value = editExisting && cur
      ? { id: String(cur.id || cur.world_id), name: String(cur.name || cur.world_name || ''), description: String(cur.description || '') }
      : { name: '', description: '' }
    worldModalOpen.value = true
  }

  async function saveWorld() {
    if (!worldDraft.value.name.trim()) return
    deps.saving.value = true
    try {
      if (worldDraft.value.id) {
        await lorebookApi.updateWorld(worldDraft.value.id, { name: worldDraft.value.name.trim(), description: worldDraft.value.description })
      } else {
        await lorebookApi.createWorld({ name: worldDraft.value.name.trim(), description: worldDraft.value.description })
      }
      worldModalOpen.value = false
      deps.toast.success(deps.t('saved'))
      await deps.loadWorldsAndBooks()
    } catch (err) { deps.toast.error(errorMessage(err)) } finally { deps.saving.value = false }
  }

  async function deleteCurrentWorld() {
    if (!deps.selectedWorldId.value || deps.currentWorldReadOnly.value) return
    const ok = await deps.toast.confirm({ title: deps.t('delete'), content: deps.selectedWorldId.value, danger: true })
    if (!ok) return
    try {
      await lorebookApi.deleteWorld(deps.selectedWorldId.value)
      deps.selectedWorldId.value = ''
      deps.toast.success(deps.t('deleted'))
      await deps.loadWorldsAndBooks()
    } catch (err) { deps.toast.error(errorMessage(err)) }
  }

  function openBookSettings() {
    const b = deps.currentBook.value as unknown as Record<string, unknown> | null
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
    if (!deps.selectedBookId.value) return
    deps.saving.value = true
    try {
      await lorebookApi.updateBook(deps.selectedBookId.value, bookSettingsDraft.value)
      bookSettingsOpen.value = false
      deps.toast.success(deps.t('saved'))
      await deps.loadWorldsAndBooks()
    } catch (err) { deps.toast.error(errorMessage(err)) } finally { deps.saving.value = false }
  }

  async function loadBindings() {
    if (!deps.selectedBookId.value) {
      bookBindings.value = []
      return
    }
    bindingsLoading.value = true
    try {
      const res = await lorebookApi.listBindings(deps.selectedBookId.value)
      bookBindings.value = res.bindings || []
    } catch (err) {
      bookBindings.value = []
      deps.toast.error(errorMessage(err))
    } finally {
      bindingsLoading.value = false
    }
  }

  function openBindings() {
    if (!deps.selectedBookId.value) return
    bindingsOpen.value = true
    void deps.loadCharacters()
    void loadBindings()
  }

  async function addBookBinding(binding: { scope_kind: string; scope_id: string }) {
    if (!deps.selectedBookId.value) return
    deps.saving.value = true
    try {
      await lorebookApi.addBinding(deps.selectedBookId.value, binding)
      deps.toast.success(deps.t('saved'))
      await loadBindings()
      await deps.loadBooksForWorld()
    } catch (err) { deps.toast.error(errorMessage(err)) } finally { deps.saving.value = false }
  }

  async function removeBookBinding(bindingId: string) {
    if (!bindingId) return
    deps.saving.value = true
    try {
      await lorebookApi.deleteBinding(bindingId)
      deps.toast.success(deps.t('deleted'))
      await loadBindings()
      await deps.loadBooksForWorld()
    } catch (err) { deps.toast.error(errorMessage(err)) } finally { deps.saving.value = false }
  }

  async function createBook() {
    const name = newBookName.value.trim()
    if (!name) return
    deps.saving.value = true
    try {
      const bookId = `book_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`
      await lorebookApi.createBook({ id: bookId, name, enabled: true })
      if (deps.selectedWorldId.value) {
        try {
          await lorebookApi.addBinding(bookId, { scope_kind: 'world', scope_id: deps.selectedWorldId.value })
        } catch (bindErr) { deps.toast.warning(errorMessage(bindErr)) }
      }
      newBookName.value = ''
      createBookOpen.value = false
      deps.selectedBookId.value = bookId
      deps.toast.success(deps.t('loreBookCreated'))
      await deps.loadBooksForWorld()
    } catch (err) { deps.toast.error(errorMessage(err)) } finally { deps.saving.value = false }
  }

  async function deleteCurrentBook() {
    if (!deps.selectedBookId.value) return
    const b = deps.currentBook.value as unknown as Record<string, unknown> | null
    if (b?.is_primary || b?.primary) {
      deps.toast.error(deps.t('primaryLorebookDeleteForbidden'))
      return
    }
    const ok = await deps.toast.confirm({ title: deps.t('deleteLorebook'), content: String(b?.name || deps.selectedBookId.value), danger: true })
    if (!ok) return
    try {
      await lorebookApi.deleteBook(deps.selectedBookId.value)
      deps.selectedBookId.value = ''
      deps.toast.success(deps.t('deleted'))
      await deps.loadBooksForWorld()
    } catch (err) { deps.toast.error(errorMessage(err)) }
  }

  async function exportCurrentBook() {
    if (!deps.selectedBookId.value) return
    try {
      const res = await lorebookApi.exportBook(deps.selectedBookId.value)
      await downloadResponse(res, `${deps.selectedBookId.value}.json`)
    } catch (err) { deps.toast.error(errorMessage(err)) }
  }

  async function handleImportBookSelect(e: Event) {
    const file = (e.target as HTMLInputElement).files?.[0]
    if (!file) return
    importFile.value = file
    try {
      const raw = JSON.parse(await file.text()) as Record<string, unknown>
      importParsedPayload.value = raw
      const binding = deps.selectedWorldId.value ? { scope_kind: 'world', scope_id: deps.selectedWorldId.value } : undefined
      importPreviewData.value = await lorebookApi.importPreview({ payload: raw, ...(binding ? { binding } : {}) })
      importPreviewOpen.value = true
    } catch (err) { deps.toast.error(errorMessage(err)) } finally { ;(e.target as HTMLInputElement).value = '' }
  }

  async function confirmImportBook(choice: LoreImportChoice) {
    if (!importParsedPayload.value) return
    deps.saving.value = true
    try {
      await lorebookApi.importBook({
        payload: importParsedPayload.value,
        ...(choice.bookId ? { book_id: choice.bookId } : {}),
        ...(choice.binding ? { binding: choice.binding } : {}),
        ...(importPreviewData.value?.plan_digest ? { plan_digest: importPreviewData.value.plan_digest } : {}),
        duplicate_policy: choice.duplicatePolicy,
      })
      importPreviewOpen.value = false
      importFile.value = null
      importParsedPayload.value = null
      deps.toast.success(deps.t('importSuccess'))
      await deps.loadWorldsAndBooks()
    } catch (err) { deps.toast.error(errorMessage(err)) } finally { deps.saving.value = false }
  }

  async function runAiGenerateLore() {
    if (!deps.selectedWorldId.value || !aiGenPrompt.value.trim()) return
    aiGenBusy.value = true
    try {
      const worldLanguage = String(deps.currentWorld.value?.language || '').trim()
      await lorebookApi.generateLore(deps.selectedWorldId.value, aiGenPrompt.value.trim(), {
        bookId: deps.selectedBookId.value || undefined,
        ...(!worldLanguage && deps.locale?.value ? { language: deps.locale.value } : {}),
      })
      aiGenOpen.value = false
      aiGenPrompt.value = ''
      deps.toast.success(deps.t('loreAiGenerate'))
      await deps.loadEntries()
    } catch (err) { deps.toast.error(errorMessage(err)) } finally { aiGenBusy.value = false }
  }

  return {
    worldModalOpen, worldDraft, createBookOpen, newBookName,
    bookSettingsOpen, bookSettingsDraft, bindingsOpen, bindingsLoading, bookBindings,
    aiGenOpen, aiGenPrompt, aiGenCount, aiGenBusy,
    importPreviewOpen, importFile, importPreviewData,
    openWorldModal, saveWorld, cloneCurrentWorld, deleteCurrentWorld,
    openBookSettings, saveBookSettings, openBindings, addBookBinding, removeBookBinding,
    createBook, deleteCurrentBook, exportCurrentBook, handleImportBookSelect, confirmImportBook,
    runAiGenerateLore,
  }
}
