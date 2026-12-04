import type { CharacterSheet, GeneratedRuleResponse, GmStyle, StoryMode } from '@/api/types'
import { onAccessTokenChange } from '@/api/authSession'

export interface CreateDraftSource {
  /** Stable launch identity; display names must not be used here. */
  source: string
  seed?: string
}

export interface CreateDraftSnapshot {
  step: 1 | 2 | 3 | 4
  mode: 'template' | 'custom' | 'ai'
  world: string
  rule: string
  name: string
  description: string
  difficulty: string
  solo: boolean
  openRoom: boolean
  narrativePerspective: 'immersive' | 'third_person'
  narrativePerspectiveTouched: boolean
  storyMode?: StoryMode
  gmStyleFollowWorld: boolean
  gmStyle: GmStyle
  advancementMode: 'milestone' | 'xp'
  advancementAuthority: 'ai_gm' | 'gm'
  gameLanguage: string
  customName: string
  customDesc: string
  aiPrompt: string
  aiRule: string
  aiAutoRule: boolean
  aiGeneratedRule?: GeneratedRuleResponse | null
  loreChoice: string
  selectedBookIds?: string[]
  moduleId: string
  playMode: 'free' | 'adventure' | 'gal'
  adventureChoice: string
  seed: string
  characters: CharacterSheet[]
  cardControl: string[]
  mapBackgroundChoice: string
  sceneImageFile?: File | null
  mapBackgroundFile?: File | null
  /** Keeps a multi-cover default stable while a draft is restored. */
  sceneImageSelectionSeed?: string
}

interface StoredDraft {
  namespace: string
  source: string
  seed: string
  savedAt: number
  snapshot: CreateDraftSnapshot
}

const drafts = new Map<string, StoredDraft>()
let sessionNamespace = 'session:0'
let sessionIdentity = ''
let sessionGeneration = 0

/**
 * Drafts live in memory for instant route round-trips and in sessionStorage so a
 * reload (restart prompt, manual refresh, dev reload) does not throw away a
 * half-filled wizard. Files cannot be serialized and stay in memory only.
 */
const STORAGE_KEY = 'diceframe:create-draft:v1'
const STORAGE_TTL_MS = 12 * 60 * 60 * 1000
let persistTimer: ReturnType<typeof setTimeout> | null = null

function readPersistedDrafts(): Record<string, StoredDraft> {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as Record<string, StoredDraft>
    const cutoff = Date.now() - STORAGE_TTL_MS
    const result: Record<string, StoredDraft> = {}
    for (const [draftKey, draft] of Object.entries(parsed)) {
      if (!draft || typeof draft !== 'object' || !draft.snapshot) continue
      if (draft.namespace !== sessionNamespace) continue
      if (Number(draft.savedAt) < cutoff) continue
      result[draftKey] = draft
    }
    return result
  } catch {
    return {}
  }
}

function writePersistedDrafts(next: Record<string, StoredDraft>): void {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next))
  } catch {
    // Quota or blocked storage: the in-memory draft still covers route changes.
  }
}

function serializableSnapshot(snapshot: CreateDraftSnapshot): CreateDraftSnapshot {
  return { ...snapshot, sceneImageFile: null, mapBackgroundFile: null }
}

/** Debounced so typing in the wizard never serializes on every keystroke. */
function schedulePersist(): void {
  if (persistTimer) clearTimeout(persistTimer)
  persistTimer = setTimeout(() => {
    persistTimer = null
    flushCreateDraftPersistence()
  }, 250)
}

export function flushCreateDraftPersistence(): void {
  if (persistTimer) {
    clearTimeout(persistTimer)
    persistTimer = null
  }
  const persisted = readPersistedDrafts()
  for (const [draftKey, draft] of drafts.entries()) {
    if (draft.namespace === sessionNamespace) persisted[draftKey] = { ...draft, snapshot: serializableSnapshot(draft.snapshot) }
  }
  writePersistedDrafts(persisted)
}

export function setCreateDraftSession(identityToken?: string | null): void {
  const nextIdentity = identityToken || ''
  if (nextIdentity === sessionIdentity) return
  const previousIdentity = sessionIdentity
  drafts.clear()
  sessionIdentity = nextIdentity
  sessionNamespace = `session:${++sessionGeneration}`
  // A real identity switch invalidates everything. The first assignment after a
  // page load only restores the same token, so persisted drafts must survive it.
  if (previousIdentity) writePersistedDrafts({})
}

function key(source: CreateDraftSource): string {
  return JSON.stringify([sessionNamespace, source.source, source.seed || ''])
}

export function saveCreateDraft(source: CreateDraftSource, snapshot: CreateDraftSnapshot): void {
  // Deliberately omit roomPassword and all credentials from the in-memory snapshot.
  const safeSnapshot = cloneSnapshot(snapshot)
  drafts.set(key(source), { namespace: sessionNamespace, source: source.source, seed: source.seed || '', savedAt: Date.now(), snapshot: safeSnapshot })
  schedulePersist()
}

export function loadCreateDraft(source: CreateDraftSource): CreateDraftSnapshot | null {
  const draftKey = key(source)
  const exact = drafts.get(draftKey)
  if (exact) return cloneSnapshot(exact.snapshot)
  const persisted = readPersistedDrafts()[draftKey]
  if (!persisted) return null
  drafts.set(draftKey, persisted)
  return cloneSnapshot(persisted.snapshot)
}

export function clearCreateDraft(source: CreateDraftSource, seed?: string): void {
  const draftKey = key({ source: source.source, seed: seed ?? source.seed })
  drafts.delete(draftKey)
  const persisted = readPersistedDrafts()
  if (Object.hasOwn(persisted, draftKey)) {
    delete persisted[draftKey]
    writePersistedDrafts(persisted)
  }
}

export function clearCreateDraftSession(): void {
  for (const [draftKey, draft] of drafts.entries()) if (draft.namespace === sessionNamespace) drafts.delete(draftKey)
  writePersistedDrafts({})
}

export function clearAllCreateDraftsForTests(): void {
  drafts.clear()
  if (persistTimer) clearTimeout(persistTimer)
  persistTimer = null
  try { sessionStorage.removeItem(STORAGE_KEY) } catch { /* storage blocked */ }
}

/** Drops the in-memory cache only, keeping the persisted copy for reload tests. */
export function clearCreateDraftMemoryForTests(): void { drafts.clear() }

/** Auth lifecycle hook: login/token rotation must invalidate all drafts. */
export function clearCreateDraftsOnAuthChange(): void {
  drafts.clear()
  writePersistedDrafts({})
}

onAccessTokenChange(clearCreateDraftsOnAuthChange)

function clone<T>(value: T): T { return JSON.parse(JSON.stringify(value)) as T }
function cloneSnapshot(snapshot: CreateDraftSnapshot): CreateDraftSnapshot {
  return {
    ...clone({ ...snapshot, sceneImageFile: undefined, mapBackgroundFile: undefined }),
    sceneImageFile: snapshot.sceneImageFile || null,
    mapBackgroundFile: snapshot.mapBackgroundFile || null,
  }
}
