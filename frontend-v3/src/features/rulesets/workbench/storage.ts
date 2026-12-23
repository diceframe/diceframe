import { cloneDraft, isPlainObject, type WorkbenchDraft } from './draft'
import {
  WORKBENCH_PAGES,
  defaultUiState,
  isWorkbenchPage,
  type WorkbenchPage,
  type WorkbenchUiState,
} from './uiState'
import type { DepthLayer } from './types.gen'

export interface StorageLike {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
}

export const WORKBENCH_STORAGE_VERSION = 1
export const LEGACY_DRAFT_PREFIX = 'diceframe_ruleset_builder_'
const KEY_ROOT = 'df_wb_v1'
const DEPTH_VALUES: readonly DepthLayer[] = ['guided', 'full', 'workshop']

export interface WorkbenchStorageIdentity {
  ruleId: string
  /** Rule content language (`zh-CN` / `en`), NOT the UI locale. */
  contentLocale: string
  scope?: string
}

function segment(value: string): string {
  return encodeURIComponent(value)
}

function scopeOf(identity: WorkbenchStorageIdentity): string {
  return identity.scope ?? 'new'
}

export function draftStorageKey(identity: WorkbenchStorageIdentity): string {
  return `${KEY_ROOT}:draft:${segment(identity.ruleId)}:${segment(identity.contentLocale)}:${segment(scopeOf(identity))}`
}

export function uiStorageKey(identity: WorkbenchStorageIdentity): string {
  return `${KEY_ROOT}:ui:${segment(identity.ruleId)}:${segment(identity.contentLocale)}:${segment(scopeOf(identity))}`
}

export function seenStorageKey(characterId: string): string {
  return `${KEY_ROOT}:seen:${segment(characterId)}`
}

/** Legacy v2 draft key shape: `diceframe_ruleset_builder_<ruleId>_<language || 'default'>`. */
export function legacyDraftStorageKey(ruleId: string, language?: string | null): string {
  return `${LEGACY_DRAFT_PREFIX}${ruleId}_${language || 'default'}`
}

export function browserStorage(): StorageLike | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

function safeGet(storage: StorageLike | null, key: string): string | null {
  if (!storage) return null
  try {
    return storage.getItem(key)
  } catch {
    return null
  }
}

function safeSet(storage: StorageLike | null, key: string, value: string): boolean {
  if (!storage) return false
  try {
    storage.setItem(key, value)
    return true
  } catch {
    return false
  }
}

function safeRemove(storage: StorageLike | null, key: string): void {
  if (!storage) return
  try {
    storage.removeItem(key)
  } catch {
    /* ignore */
  }
}

interface DraftEnvelope {
  schema_version: number
  rule_id: string
  locale: string
  scope: string
  saved_at: number
  draft: WorkbenchDraft
}

type ParsedDraftEnvelope =
  | { kind: 'ok'; data: DraftEnvelope }
  | { kind: 'future' }
  | { kind: 'invalid' }

function parseDraftEnvelope(raw: string): ParsedDraftEnvelope {
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return { kind: 'invalid' }
  }
  if (!isPlainObject(parsed)) return { kind: 'invalid' }
  const version = parsed.schema_version
  if (typeof version !== 'number' || !Number.isInteger(version)) return { kind: 'invalid' }
  if (version !== WORKBENCH_STORAGE_VERSION) return { kind: 'future' }
  if (
    typeof parsed.rule_id !== 'string'
    || typeof parsed.locale !== 'string'
    || typeof parsed.scope !== 'string'
    || typeof parsed.saved_at !== 'number'
    || !isPlainObject(parsed.draft)
  ) {
    return { kind: 'invalid' }
  }
  return { kind: 'ok', data: parsed as unknown as DraftEnvelope }
}

export interface LoadDraftOptions {
  legacyLanguage?: string | null
  migrateLegacy?: boolean
  now?: () => number
}

export interface LoadedDraft {
  draft: WorkbenchDraft | null
  restored: boolean
  restoredFromLegacy: boolean
}

const NO_DRAFT: LoadedDraft = { draft: null, restored: false, restoredFromLegacy: false }

/**
 * Read the persisted draft for `identity`.
 *
 * - A valid v1 envelope wins; a newer/unknown `schema_version` blocks both
 *   reading and legacy migration so future data is never overwritten.
 * - Missing/corrupted v1 storage falls back to the legacy v2 key (only for the
 *   `new` creation scope): read once, write the new envelope, keep the old key.
 */
export function loadDraft(
  storage: StorageLike | null,
  identity: WorkbenchStorageIdentity,
  options: LoadDraftOptions = {},
): LoadedDraft {
  if (!storage) return { ...NO_DRAFT }
  const raw = safeGet(storage, draftStorageKey(identity))
  if (raw !== null) {
    const envelope = parseDraftEnvelope(raw)
    if (envelope.kind === 'future') return { ...NO_DRAFT }
    if (envelope.kind === 'ok') {
      const data = envelope.data
      if (
        data.rule_id === identity.ruleId
        && data.locale === identity.contentLocale
        && data.scope === scopeOf(identity)
      ) {
        return { draft: cloneDraft(data.draft), restored: true, restoredFromLegacy: false }
      }
      return { ...NO_DRAFT }
    }
  }
  if (scopeOf(identity) !== 'new' || options.migrateLegacy === false) return { ...NO_DRAFT }
  const legacyKey = legacyDraftStorageKey(identity.ruleId, options.legacyLanguage ?? identity.contentLocale)
  const legacyRaw = safeGet(storage, legacyKey)
  if (legacyRaw === null) return { ...NO_DRAFT }
  let legacyParsed: unknown
  try {
    legacyParsed = JSON.parse(legacyRaw)
  } catch {
    return { ...NO_DRAFT }
  }
  if (!isPlainObject(legacyParsed)) return { ...NO_DRAFT }
  const draft = cloneDraft(legacyParsed as WorkbenchDraft)
  saveDraft(storage, identity, draft, options.now)
  return { draft, restored: true, restoredFromLegacy: true }
}

/**
 * Persist the draft. Refuses to overwrite an envelope with an unknown
 * (not-current) `schema_version`; corrupted JSON may be overwritten.
 */
export function saveDraft(
  storage: StorageLike | null,
  identity: WorkbenchStorageIdentity,
  draft: WorkbenchDraft,
  now: () => number = Date.now,
): boolean {
  if (!storage) return false
  const key = draftStorageKey(identity)
  const existing = safeGet(storage, key)
  if (existing !== null) {
    let parsed: unknown
    try {
      parsed = JSON.parse(existing)
    } catch {
      parsed = null
    }
    if (
      isPlainObject(parsed)
      && typeof parsed.schema_version === 'number'
      && parsed.schema_version !== WORKBENCH_STORAGE_VERSION
    ) {
      return false
    }
  }
  const envelope: DraftEnvelope = {
    schema_version: WORKBENCH_STORAGE_VERSION,
    rule_id: identity.ruleId,
    locale: identity.contentLocale,
    scope: scopeOf(identity),
    saved_at: now(),
    draft,
  }
  return safeSet(storage, key, JSON.stringify(envelope))
}

export function clearDraft(storage: StorageLike | null, identity: WorkbenchStorageIdentity): void {
  safeRemove(storage, draftStorageKey(identity))
}

interface UiEnvelope {
  schema_version: number
  depth: DepthLayer
  page: WorkbenchPage
  overrides: Record<string, boolean>
}

export function saveUiState(
  storage: StorageLike | null,
  identity: WorkbenchStorageIdentity,
  ui: WorkbenchUiState,
): boolean {
  if (!storage) return false
  const key = uiStorageKey(identity)
  const existing = safeGet(storage, key)
  if (existing !== null) {
    let parsed: unknown
    try {
      parsed = JSON.parse(existing)
    } catch {
      parsed = null
    }
    if (
      isPlainObject(parsed)
      && typeof parsed.schema_version === 'number'
      && parsed.schema_version !== WORKBENCH_STORAGE_VERSION
    ) {
      return false
    }
  }
  const envelope: UiEnvelope = {
    schema_version: WORKBENCH_STORAGE_VERSION,
    depth: ui.depth,
    page: ui.page,
    overrides: { ...ui.overrides },
  }
  return safeSet(storage, key, JSON.stringify(envelope))
}

export function loadUiState(
  storage: StorageLike | null,
  identity: WorkbenchStorageIdentity,
): WorkbenchUiState | null {
  const raw = safeGet(storage, uiStorageKey(identity))
  if (raw === null) return null
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return null
  }
  if (!isPlainObject(parsed) || parsed.schema_version !== WORKBENCH_STORAGE_VERSION) return null
  const base = defaultUiState()
  const depth = DEPTH_VALUES.includes(parsed.depth as DepthLayer) ? (parsed.depth as DepthLayer) : base.depth
  const page = isWorkbenchPage(parsed.page) ? parsed.page : base.page
  const overrides: Record<string, boolean> = {}
  if (isPlainObject(parsed.overrides)) {
    for (const [key, value] of Object.entries(parsed.overrides)) {
      if (typeof value === 'boolean') overrides[key] = value
    }
  }
  return { depth, page, overrides }
}

/** Whole-character seen marker kept for callers of the legacy API (`'1'`). */
export function markCharacterSeen(storage: StorageLike | null, characterId: string): void {
  if (!characterId) return
  safeSet(storage, seenStorageKey(characterId), '1')
}

export function isCharacterSeen(storage: StorageLike | null, characterId: string): boolean {
  if (!characterId) return false
  const state = parseSeenState(safeGet(storage, seenStorageKey(characterId)))
  return state !== null && (state.legacy || state.pages.length > 0)
}

export function clearCharacterSeen(storage: StorageLike | null, characterId: string): void {
  if (!characterId) return
  safeRemove(storage, seenStorageKey(characterId))
}

interface SeenPagesState {
  legacy: boolean
  revision: string
  pages: WorkbenchPage[]
}

function parseSeenState(raw: string | null): SeenPagesState | null {
  if (raw === null) return null
  // Legacy `'1'` meant "this character was seen"; treat it as every page read
  // until a per-page write replaces it with the revisioned structure.
  if (raw === '1') return { legacy: true, revision: '', pages: [...WORKBENCH_PAGES] }
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return null
  }
  if (!isPlainObject(parsed)) return null
  if (parsed.schema_version !== WORKBENCH_STORAGE_VERSION) return null
  if (typeof parsed.revision !== 'string' || !Array.isArray(parsed.pages)) return null
  const pages = new Set<WorkbenchPage>()
  for (const page of parsed.pages) {
    if (isWorkbenchPage(page)) pages.add(page)
  }
  return { legacy: false, revision: parsed.revision, pages: [...pages] }
}

/** Read the book pages already seen for one character and revision. */
export function loadSeenPages(
  storage: StorageLike | null,
  characterId: string,
  revision: string,
): WorkbenchPage[] {
  if (!characterId || !revision) return []
  const state = parseSeenState(safeGet(storage, seenStorageKey(characterId)))
  if (!state) return []
  if (state.legacy) return [...state.pages]
  if (state.revision !== revision) return []
  return [...state.pages]
}

/** Rewrite a legacy whole-character seen marker into a revisioned page state. */
export function migrateLegacySeenPages(
  storage: StorageLike | null,
  characterId: string,
  revision: string,
): void {
  if (!characterId || !revision) return
  const raw = safeGet(storage, seenStorageKey(characterId))
  if (raw !== '1') return
  safeSet(storage, seenStorageKey(characterId), JSON.stringify({
    schema_version: WORKBENCH_STORAGE_VERSION,
    revision,
    pages: [...WORKBENCH_PAGES],
  }))
}

/** Mark one book page as seen for the current character revision. */
export function markPageSeen(
  storage: StorageLike | null,
  characterId: string,
  revision: string,
  page: WorkbenchPage,
): void {
  if (!characterId || !revision || !isWorkbenchPage(page)) return
  const state = parseSeenState(safeGet(storage, seenStorageKey(characterId)))
  const pages = new Set<WorkbenchPage>()
  if (state && (state.legacy || state.revision === revision)) {
    for (const seen of state.pages) pages.add(seen)
  }
  pages.add(page)
  safeSet(storage, seenStorageKey(characterId), JSON.stringify({
    schema_version: WORKBENCH_STORAGE_VERSION,
    revision,
    pages: [...pages],
  }))
}
