import { describe, expect, it } from 'vitest'
import { emptyDraft, setDraftPath } from '../draft'
import {
  clearCharacterSeen,
  clearDraft,
  draftStorageKey,
  isCharacterSeen,
  legacyDraftStorageKey,
  loadDraft,
  loadSeenPages,
  loadUiState,
  markCharacterSeen,
  markPageSeen,
  migrateLegacySeenPages,
  saveDraft,
  saveUiState,
  seenStorageKey,
  uiStorageKey,
  type StorageLike,
  type WorkbenchStorageIdentity,
} from '../storage'
import { defaultUiState } from '../uiState'

interface MemoryStorage extends StorageLike {
  data: Map<string, string>
}

function memoryStorage(): MemoryStorage {
  const data = new Map<string, string>()
  return {
    data,
    getItem: (key) => (data.has(key) ? data.get(key)! : null),
    setItem: (key, value) => {
      data.set(key, value)
    },
    removeItem: (key) => {
      data.delete(key)
    },
  }
}

const IDENTITY: WorkbenchStorageIdentity = { ruleId: 'dnd2024_srd', contentLocale: 'zh-CN', scope: 'new' }
const NOW = () => 1234

function draftNamed(name: string) {
  return setDraftPath(emptyDraft('zh-CN'), 'name', name)
}

describe('workbench storage', () => {
  it('builds locale-aware keys with encoded segments', () => {
    expect(draftStorageKey(IDENTITY)).toBe('df_wb_v1:draft:dnd2024_srd:zh-CN:new')
    expect(draftStorageKey({ ruleId: 'dnd2024_srd', contentLocale: 'en' })).toBe('df_wb_v1:draft:dnd2024_srd:en:new')
    expect(draftStorageKey({ ruleId: 'rule:with space', contentLocale: 'zh-CN', scope: 'card:abc/1' }))
      .toBe('df_wb_v1:draft:rule%3Awith%20space:zh-CN:card%3Aabc%2F1')
    expect(uiStorageKey(IDENTITY)).toBe('df_wb_v1:ui:dnd2024_srd:zh-CN:new')
    expect(seenStorageKey('card/1')).toBe('df_wb_v1:seen:card%2F1')
    expect(legacyDraftStorageKey('dnd2024_srd', 'zh-CN')).toBe('diceframe_ruleset_builder_dnd2024_srd_zh-CN')
    expect(legacyDraftStorageKey('dnd2024_srd', '')).toBe('diceframe_ruleset_builder_dnd2024_srd_default')
    expect(legacyDraftStorageKey('dnd2024_srd', null)).toBe('diceframe_ruleset_builder_dnd2024_srd_default')
  })

  it('round-trips a draft envelope', () => {
    const storage = memoryStorage()
    expect(saveDraft(storage, IDENTITY, draftNamed('Aria'), NOW)).toBe(true)
    const envelope = JSON.parse(storage.data.get(draftStorageKey(IDENTITY))!)
    expect(envelope).toEqual({
      schema_version: 1,
      rule_id: 'dnd2024_srd',
      locale: 'zh-CN',
      scope: 'new',
      saved_at: 1234,
      draft: draftNamed('Aria'),
    })
    const loaded = loadDraft(storage, IDENTITY)
    expect(loaded).toEqual({ draft: draftNamed('Aria'), restored: true, restoredFromLegacy: false })
  })

  it('drops envelopes on identity mismatch or unknown schema_version', () => {
    const storage = memoryStorage()
    saveDraft(storage, IDENTITY, draftNamed('Stored'), NOW)
    expect(loadDraft(storage, { ...IDENTITY, contentLocale: 'en' }).restored).toBe(false)
    expect(loadDraft(storage, { ...IDENTITY, scope: 'card:x' }).restored).toBe(false)
    expect(loadDraft(storage, { ...IDENTITY, ruleId: 'other_rule' }).restored).toBe(false)

    const future = { schema_version: 2, rule_id: 'dnd2024_srd', locale: 'zh-CN', scope: 'new', saved_at: 1, draft: { name: 'Future' } }
    storage.data.set(draftStorageKey(IDENTITY), JSON.stringify(future))
    expect(loadDraft(storage, IDENTITY)).toEqual({ draft: null, restored: false, restoredFromLegacy: false })
  })

  it('ignores corrupted JSON and non-object drafts', () => {
    const storage = memoryStorage()
    storage.data.set(draftStorageKey(IDENTITY), '{broken')
    expect(loadDraft(storage, IDENTITY).restored).toBe(false)
    const badDraft = { schema_version: 1, rule_id: 'dnd2024_srd', locale: 'zh-CN', scope: 'new', saved_at: 1, draft: [] }
    storage.data.set(draftStorageKey(IDENTITY), JSON.stringify(badDraft))
    expect(loadDraft(storage, IDENTITY).restored).toBe(false)
  })

  it('migrates a legacy v2 draft once for the new scope and keeps the old key', () => {
    const storage = memoryStorage()
    const legacyKey = legacyDraftStorageKey('dnd2024_srd', 'zh-CN')
    storage.data.set(legacyKey, JSON.stringify({ locale: 'zh-CN', name: 'Old Hero', class_ref: 'class:fighter' }))
    const loaded = loadDraft(storage, IDENTITY, { legacyLanguage: 'zh-CN', now: NOW })
    expect(loaded.restored).toBe(true)
    expect(loaded.restoredFromLegacy).toBe(true)
    expect(loaded.draft?.name).toBe('Old Hero')
    expect(loaded.draft?.class_ref).toBe('class:fighter')
    expect(storage.data.has(legacyKey)).toBe(true)
    const written = JSON.parse(storage.data.get(draftStorageKey(IDENTITY))!)
    expect(written.schema_version).toBe(1)
    expect(written.draft.name).toBe('Old Hero')

    // Arrays / scalars in the legacy slot are ignored.
    const bad = memoryStorage()
    bad.data.set(legacyKey, '[1,2,3]')
    expect(loadDraft(bad, IDENTITY).restored).toBe(false)
    expect(bad.data.has(draftStorageKey(IDENTITY))).toBe(false)

    // Legacy keys only apply to the fresh-creation scope.
    const otherScope = memoryStorage()
    otherScope.data.set(legacyKey, JSON.stringify({ name: 'Old Hero' }))
    expect(loadDraft(otherScope, { ...IDENTITY, scope: 'card:card-1' }).restored).toBe(false)
    expect(otherScope.data.has(draftStorageKey({ ...IDENTITY, scope: 'card:card-1' }))).toBe(false)
  })

  it('prefers a valid new envelope and never migrates over an unknown version', () => {
    const storage = memoryStorage()
    storage.data.set(legacyDraftStorageKey('dnd2024_srd', 'zh-CN'), JSON.stringify({ name: 'Old' }))
    saveDraft(storage, IDENTITY, draftNamed('New'), NOW)
    const loaded = loadDraft(storage, IDENTITY)
    expect(loaded.draft?.name).toBe('New')
    expect(loaded.restoredFromLegacy).toBe(false)

    const futureStorage = memoryStorage()
    const future = { schema_version: 2, rule_id: 'dnd2024_srd', locale: 'zh-CN', scope: 'new', saved_at: 1, draft: { name: 'Future' } }
    futureStorage.data.set(draftStorageKey(IDENTITY), JSON.stringify(future))
    futureStorage.data.set(legacyDraftStorageKey('dnd2024_srd', 'zh-CN'), JSON.stringify({ name: 'Old' }))
    expect(loadDraft(futureStorage, IDENTITY)).toEqual({ draft: null, restored: false, restoredFromLegacy: false })
    expect(JSON.parse(futureStorage.data.get(draftStorageKey(IDENTITY))!).draft.name).toBe('Future')
  })

  it('skips legacy keys when migration is disabled', () => {
    const storage = memoryStorage()
    storage.data.set(legacyDraftStorageKey('dnd2024_srd', 'zh-CN'), JSON.stringify({ name: 'Old' }))
    expect(loadDraft(storage, IDENTITY, { migrateLegacy: false }).restored).toBe(false)
  })

  it('round-trips UI state and sanitizes invalid fields', () => {
    const storage = memoryStorage()
    const state = { depth: 'full' as const, page: 'spells' as const, overrides: { cantrips: false } }
    expect(saveUiState(storage, IDENTITY, state)).toBe(true)
    expect(loadUiState(storage, IDENTITY)).toEqual(state)

    storage.data.set(uiStorageKey(IDENTITY), JSON.stringify({
      schema_version: 1,
      depth: 'bogus',
      page: 'nope',
      overrides: { ok: true, bad: 'yes', other: false },
    }))
    expect(loadUiState(storage, IDENTITY)).toEqual({
      ...defaultUiState(),
      overrides: { ok: true, other: false },
    })

    storage.data.set(uiStorageKey(IDENTITY), JSON.stringify({ schema_version: 2, depth: 'full', page: 'spells', overrides: {} }))
    expect(loadUiState(storage, IDENTITY)).toBeNull()
  })

  it('stores seen pages per character revision and keeps legacy seen markers compatible', () => {
    const storage = memoryStorage()
    expect(loadSeenPages(storage, 'card-1', 'rev1:1')).toEqual([])
    markPageSeen(storage, 'card-1', 'rev1:1', 'spells')
    markPageSeen(storage, 'card-1', 'rev1:1', 'spells')
    expect(loadSeenPages(storage, 'card-1', 'rev1:1')).toEqual(['spells'])
    expect(loadSeenPages(storage, 'card-1', 'rev2:2')).toEqual([])
    expect(isCharacterSeen(storage, 'card-1')).toBe(true)

    markPageSeen(storage, 'card-1', 'rev2:2', 'persona')
    expect(loadSeenPages(storage, 'card-1', 'rev2:2')).toEqual(['persona'])
    expect(loadSeenPages(storage, 'other', 'rev2:2')).toEqual([])
    markPageSeen(storage, 'card-1', 'rev2:2', 'bogus' as never)
    expect(loadSeenPages(storage, 'card-1', 'rev2:2')).toEqual(['persona'])

    const legacy = memoryStorage()
    markCharacterSeen(legacy, 'card-2')
    expect(loadSeenPages(legacy, 'card-2', 'rev1:1')).toHaveLength(5)
    expect(loadSeenPages(legacy, 'card-2', 'rev1:1')).toContain('spells')
    markPageSeen(legacy, 'card-2', 'rev1:1', 'spells')
    const migrated = JSON.parse(legacy.data.get(seenStorageKey('card-2'))!)
    expect(migrated).toMatchObject({ schema_version: 1, revision: 'rev1:1' })
    expect(migrated.pages).toHaveLength(5)
    expect(loadSeenPages(legacy, 'card-2', 'rev2:2')).toEqual([])

    const legacyMigrated = memoryStorage()
    markCharacterSeen(legacyMigrated, 'card-4')
    migrateLegacySeenPages(legacyMigrated, 'card-4', 'rev1:1')
    const migratedState = JSON.parse(legacyMigrated.data.get(seenStorageKey('card-4'))!)
    expect(migratedState).toMatchObject({ schema_version: 1, revision: 'rev1:1' })
    expect(migratedState.pages).toHaveLength(5)
    expect(loadSeenPages(legacyMigrated, 'card-4', 'rev1:1')).toHaveLength(5)
    expect(loadSeenPages(legacyMigrated, 'card-4', 'rev2:2')).toEqual([])
    expect(isCharacterSeen(legacyMigrated, 'card-4')).toBe(true)

    const missingVersion = memoryStorage()
    missingVersion.data.set(seenStorageKey('card-5'), JSON.stringify({ revision: 'rev1:1', pages: ['spells'] }))
    expect(loadSeenPages(missingVersion, 'card-5', 'rev1:1')).toEqual([])

    const corrupted = memoryStorage()
    corrupted.data.set(seenStorageKey('card-3'), '{broken')
    expect(loadSeenPages(corrupted, 'card-3', 'rev1:1')).toEqual([])
    expect(isCharacterSeen(corrupted, 'card-3')).toBe(false)
    markPageSeen(corrupted, 'card-3', 'rev1:1', 'features')
    expect(loadSeenPages(corrupted, 'card-3', 'rev1:1')).toEqual(['features'])
  })

  it('tracks seen flags and survives throwing storage', () => {
    const storage = memoryStorage()
    expect(isCharacterSeen(storage, 'card-1')).toBe(false)
    markCharacterSeen(storage, 'card-1')
    expect(storage.data.get(seenStorageKey('card-1'))).toBe('1')
    expect(isCharacterSeen(storage, 'card-1')).toBe(true)
    clearCharacterSeen(storage, 'card-1')
    expect(isCharacterSeen(storage, 'card-1')).toBe(false)

    const throwing: StorageLike = {
      getItem: () => {
        throw new Error('denied')
      },
      setItem: () => {
        throw new Error('quota')
      },
      removeItem: () => {
        throw new Error('denied')
      },
    }
    expect(saveDraft(throwing, IDENTITY, draftNamed('X'))).toBe(false)
    expect(loadDraft(throwing, IDENTITY).restored).toBe(false)
    expect(loadUiState(throwing, IDENTITY)).toBeNull()
    expect(() => markCharacterSeen(throwing, 'card-1')).not.toThrow()
    expect(() => clearDraft(throwing, IDENTITY)).not.toThrow()
  })

  it('refuses to overwrite an unknown schema_version but overwrites corrupted JSON', () => {
    const storage = memoryStorage()
    const future = { schema_version: 2, rule_id: 'dnd2024_srd', locale: 'zh-CN', scope: 'new', saved_at: 1, draft: { name: 'Future' } }
    storage.data.set(draftStorageKey(IDENTITY), JSON.stringify(future))
    expect(saveDraft(storage, IDENTITY, draftNamed('Old App'), NOW)).toBe(false)
    expect(JSON.parse(storage.data.get(draftStorageKey(IDENTITY))!).draft.name).toBe('Future')

    storage.data.set(draftStorageKey(IDENTITY), '{broken')
    expect(saveDraft(storage, IDENTITY, draftNamed('Recovered'), NOW)).toBe(true)
    expect(loadDraft(storage, IDENTITY).draft?.name).toBe('Recovered')
  })
})
