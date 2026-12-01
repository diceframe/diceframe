import { computed, ref, watch, type Ref } from 'vue'
import {
  compactConversation,
  storedConversationMessages,
  useAssistant,
  type AssistantMessage,
} from '@/composables/useAssistant'

/*
 * DF Agent conversation history. The transcript lives in this browser (the
 * agent receives it with every request); each conversation also remembers
 * its own server session id so approvals and drafts come back with it. The
 * active conversation keeps using useAssistant's storage for the global
 * assistant, or a project-scoped storage key when an explicit scoped target
 * is passed (e.g. Creator Studio).
 */

export const ASSISTANT_CONVERSATIONS_STORAGE_KEY = 'diceframe_assistant_conversations'
export const MAX_ASSISTANT_CONVERSATIONS = 30
const TITLE_CHARS = 28

export interface AssistantConversation {
  id: string
  title: string
  customTitle?: boolean
  createdAt: number
  updatedAt: number
  sessionId: string | null
  messages: AssistantMessage[]
}

export interface ScopedConversationTarget {
  messages: Ref<AssistantMessage[]>
  streaming: Ref<boolean>
  actionBusy: Ref<boolean>
  sessionId: Ref<string | null>
  /** Scope whose transcript the assistant currently holds, when known. */
  activeScope?: { readonly value: string }
  /** Flush the outgoing scope before the assistant switches away from it. */
  onBeforeScopeChange?: (listener: (previousScope: string, nextScope: string) => void) => () => void
  clear: () => void
  loadConversation: (messages: AssistantMessage[], sessionId: string | null) => Promise<void>
}

export interface AssistantConversationsOptions {
  scope?: Ref<string | undefined>
  assistant?: ScopedConversationTarget
}

interface StoredArchive { activeId: string; items: AssistantConversation[] }

function scopedStorageKey(scope: string): string {
  return scope ? `diceframe_creator_assistant_conversations_${encodeURIComponent(scope)}` : ''
}

function newId(): string {
  try { return crypto.randomUUID() } catch { return `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}` }
}

function isConversation(value: unknown): value is AssistantConversation {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const record = value as Record<string, unknown>
  return typeof record.id === 'string' && typeof record.title === 'string'
    && typeof record.createdAt === 'number' && typeof record.updatedAt === 'number'
    && (record.sessionId === null || typeof record.sessionId === 'string')
}

function readArchive(storageKey = ASSISTANT_CONVERSATIONS_STORAGE_KEY): StoredArchive {
  if (!storageKey) return { activeId: '', items: [] }
  try {
    const parsed = JSON.parse(localStorage.getItem(storageKey) || 'null') as Partial<StoredArchive> | null
    const items = Array.isArray(parsed?.items)
      ? parsed.items.filter(isConversation).map(item => ({ ...item, messages: storedConversationMessages(item.messages) }))
      : []
    return { activeId: typeof parsed?.activeId === 'string' ? parsed.activeId : '', items }
  } catch {
    return { activeId: '', items: [] }
  }
}

export function conversationTitle(messages: AssistantMessage[], fallback: string): string {
  const first = messages.find(message => message.role === 'user' && message.content.trim())
  const text = (first?.content || '').replace(/\s+/g, ' ').trim()
  if (!text) return fallback
  return text.length > TITLE_CHARS ? `${text.slice(0, TITLE_CHARS)}…` : text
}

const stored = readArchive()
const items = ref<AssistantConversation[]>(stored.items)
const activeId = ref(stored.activeId || newId())
let watching = false

function saveArchive(storageKey: string, currentActiveId: string, currentItems: AssistantConversation[]): void {
  if (!storageKey) return
  try {
    localStorage.setItem(storageKey, JSON.stringify({ activeId: currentActiveId, items: currentItems }))
  } catch { /* Storage is optional; history stays available for this session. */ }
}

function save(): void {
  saveArchive(ASSISTANT_CONVERSATIONS_STORAGE_KEY, activeId.value, items.value)
}

function sortAndTrimList(list: AssistantConversation[]): void {
  list.sort((left, right) => right.updatedAt - left.updatedAt)
  if (list.length > MAX_ASSISTANT_CONVERSATIONS) list.splice(MAX_ASSISTANT_CONVERSATIONS)
}

function sortAndTrim(): void {
  sortAndTrimList(items.value)
}

/** Copy the active conversation into the archive; empty ones are not kept. */
function syncActive(): void {
  const { messages, sessionId } = useAssistant()
  const index = items.value.findIndex(item => item.id === activeId.value)
  if (!messages.value.length) {
    if (index >= 0 && !items.value[index].messages.length) items.value.splice(index, 1)
    save()
    return
  }
  const snapshot = compactConversation(JSON.parse(JSON.stringify(messages.value)) as AssistantMessage[])
  const previous = index >= 0 ? items.value[index] : null
  const changed = !previous || JSON.stringify(previous.messages) !== JSON.stringify(snapshot) || previous.sessionId !== sessionId.value
  const entry: AssistantConversation = {
    id: activeId.value,
    title: previous?.customTitle ? previous.title : conversationTitle(snapshot, previous?.title || ''),
    customTitle: previous?.customTitle,
    createdAt: previous?.createdAt || Date.now(),
    updatedAt: changed ? Date.now() : previous.updatedAt,
    sessionId: sessionId.value,
    messages: snapshot,
  }
  if (index >= 0) items.value.splice(index, 1, entry)
  else items.value.unshift(entry)
  sortAndTrim()
  save()
}

function ensureWatching(): void {
  if (watching) return
  watching = true
  const { messages, streaming, actionBusy, sessionId } = useAssistant()
  // Archive at rest points rather than on every streamed character.
  watch([streaming, actionBusy, messages, () => messages.value.length, sessionId], () => {
    if (!streaming.value && !actionBusy.value) syncActive()
  })
}

function busy(): boolean {
  const { streaming, actionBusy } = useAssistant()
  return streaming.value || actionBusy.value
}

function startNew(): boolean {
  if (busy()) return false
  syncActive()
  activeId.value = newId()
  useAssistant().clear()
  save()
  return true
}

async function open(id: string): Promise<boolean> {
  if (busy() || id === activeId.value) return false
  const target = items.value.find(item => item.id === id)
  if (!target) return false
  syncActive()
  activeId.value = target.id
  save()
  await useAssistant().loadConversation(target.messages, target.sessionId)
  return true
}

async function remove(id: string): Promise<boolean> {
  if (id === activeId.value) {
    if (busy()) return false
    items.value = items.value.filter(item => item.id !== id)
    const next = items.value[0]
    if (next) {
      activeId.value = next.id
      save()
      await useAssistant().loadConversation(next.messages, next.sessionId)
    } else {
      activeId.value = newId()
      useAssistant().clear()
      save()
    }
    return true
  }
  items.value = items.value.filter(item => item.id !== id)
  save()
  return true
}

function rename(id: string, title: string): void {
  const value = title.replace(/\s+/g, ' ').trim().slice(0, 60)
  const target = items.value.find(item => item.id === id)
  if (!target || !value) return
  target.title = value
  target.customTitle = true
  save()
}

function createScopedConversations(scope: Ref<string | undefined>, assistant: ScopedConversationTarget) {
  let currentScope = ''
  const scopedItems = ref<AssistantConversation[]>([])
  const scopedActiveId = ref(newId())
  // Bumped for every async selection so a stale load cannot report success on
  // top of a newer conversation or a different project.
  let selectionGeneration = 0

  function currentKey(): string {
    return scopedStorageKey(currentScope)
  }

  function saveScoped(): void {
    saveArchive(currentKey(), scopedActiveId.value, scopedItems.value)
  }

  function loadScope(nextScope: string): void {
    currentScope = nextScope
    const archive = readArchive(scopedStorageKey(nextScope))
    scopedItems.value = archive.items
    scopedActiveId.value = archive.activeId || newId()
  }

  /** Archive the assistant transcript into `targetScope` when it belongs there. */
  function archiveScoped(targetScope: string): void {
    if (!targetScope || targetScope !== currentScope) return
    // Guard against cross-project writes: the assistant may already have
    // switched scopes by the time a watcher runs.
    if (assistant.activeScope && assistant.activeScope.value !== currentScope) return
    const index = scopedItems.value.findIndex(item => item.id === scopedActiveId.value)
    if (!assistant.messages.value.length) {
      if (index >= 0 && !scopedItems.value[index].messages.length) scopedItems.value.splice(index, 1)
      saveArchive(scopedStorageKey(targetScope), scopedActiveId.value, scopedItems.value)
      return
    }
    const snapshot = compactConversation(JSON.parse(JSON.stringify(assistant.messages.value)) as AssistantMessage[])
    const previous = index >= 0 ? scopedItems.value[index] : null
    const changed = !previous
      || JSON.stringify(previous.messages) !== JSON.stringify(snapshot)
      || previous.sessionId !== assistant.sessionId.value
    const entry: AssistantConversation = {
      id: scopedActiveId.value,
      title: previous?.customTitle ? previous.title : conversationTitle(snapshot, previous?.title || ''),
      customTitle: previous?.customTitle,
      createdAt: previous?.createdAt || Date.now(),
      updatedAt: changed ? Date.now() : previous.updatedAt,
      sessionId: assistant.sessionId.value,
      messages: snapshot,
    }
    if (index >= 0) scopedItems.value.splice(index, 1, entry)
    else scopedItems.value.unshift(entry)
    sortAndTrimList(scopedItems.value)
    saveArchive(scopedStorageKey(targetScope), scopedActiveId.value, scopedItems.value)
  }

  function syncScoped(): void {
    if (!currentScope || currentScope !== String(scope.value || '')) return
    archiveScoped(currentScope)
  }

  // Flush the outgoing scope before the assistant switches `activeScope`.
  // Watcher order alone is unsafe: this composable's `scope` watcher may run
  // after the assistant has already loaded the next project's transcript.
  assistant.onBeforeScopeChange?.((previousScope) => { archiveScoped(previousScope) })

  watch(scope, value => {
    const nextScope = String(value || '')
    // Fallback for when this watcher runs first; a no-op if the pre-switch
    // hook already archived (the assistant now belongs to the next scope).
    archiveScoped(currentScope)
    loadScope(nextScope)
  }, { immediate: true })
  watch(
    [assistant.streaming, assistant.actionBusy, assistant.messages, () => assistant.messages.value.length, assistant.sessionId],
    () => {
      if (!assistant.streaming.value && !assistant.actionBusy.value) syncScoped()
    },
  )

  function scopedBusy(): boolean {
    return assistant.streaming.value || assistant.actionBusy.value
  }

  function scopedStartNew(): boolean {
    if (scopedBusy() || !currentScope) return false
    selectionGeneration += 1
    syncScoped()
    scopedActiveId.value = newId()
    assistant.clear()
    saveScoped()
    return true
  }

  async function scopedOpen(id: string): Promise<boolean> {
    if (scopedBusy() || !currentScope || id === scopedActiveId.value) return false
    const target = scopedItems.value.find(item => item.id === id)
    if (!target) return false
    const generation = ++selectionGeneration
    const scopeAtStart = currentScope
    syncScoped()
    scopedActiveId.value = target.id
    saveScoped()
    await assistant.loadConversation(target.messages, target.sessionId)
    if (generation !== selectionGeneration || currentScope !== scopeAtStart) return false
    return true
  }

  async function scopedRemove(id: string): Promise<boolean> {
    if (!currentScope) return false
    if (id === scopedActiveId.value) {
      if (scopedBusy()) return false
      const generation = ++selectionGeneration
      const scopeAtStart = currentScope
      scopedItems.value = scopedItems.value.filter(item => item.id !== id)
      const next = scopedItems.value[0]
      if (next) {
        scopedActiveId.value = next.id
        saveScoped()
        await assistant.loadConversation(next.messages, next.sessionId)
        if (generation !== selectionGeneration || currentScope !== scopeAtStart) return false
      } else {
        scopedActiveId.value = newId()
        assistant.clear()
        saveScoped()
      }
      return true
    }
    selectionGeneration += 1
    scopedItems.value = scopedItems.value.filter(item => item.id !== id)
    saveScoped()
    return true
  }

  function scopedRename(id: string, title: string): void {
    const value = title.replace(/\s+/g, ' ').trim().slice(0, 60)
    const target = scopedItems.value.find(item => item.id === id)
    if (!target || !value) return
    target.title = value
    target.customTitle = true
    saveScoped()
  }

  const conversations = computed(() => scopedItems.value)
  return {
    conversations,
    activeId: scopedActiveId,
    startNew: scopedStartNew,
    open: scopedOpen,
    remove: scopedRemove,
    rename: scopedRename,
    sync: syncScoped,
  }
}

export function useAssistantConversations(options?: AssistantConversationsOptions) {
  if (options?.assistant && options.scope) {
    return createScopedConversations(options.scope, options.assistant)
  }
  ensureWatching()
  const conversations = computed(() => items.value)
  return { conversations, activeId, startNew, open, remove, rename, sync: syncActive }
}
