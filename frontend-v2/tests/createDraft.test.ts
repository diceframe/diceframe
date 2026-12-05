import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAccessToken } from '../src/api/client'
import {
  clearAllCreateDraftsForTests,
  clearCreateDraft,
  clearCreateDraftSession,
  flushCreateDraftPersistence,
  loadCreateDraft,
  saveCreateDraft,
  setCreateDraftSession,
  type CreateDraftSnapshot,
} from '../src/features/create/createDraft'

const STORAGE_KEY = 'diceframe:create-draft:v1'
const source = { source: 'overview:create', seed: '' }

/** A page load: modules are evaluated again and only sessionStorage survives. */
async function loadPage(token: string) {
  vi.resetModules()
  const draft = await import('../src/features/create/createDraft')
  // CreateView binds the session before its first draft read on every mount.
  draft.setCreateDraftSession(token)
  return draft
}

function storedSessionText(): string {
  return Array.from({ length: sessionStorage.length }, (_, index) => sessionStorage.getItem(sessionStorage.key(index) ?? '')).join('\n')
}

const snapshot = (overrides: Partial<CreateDraftSnapshot> = {}): CreateDraftSnapshot => ({
  step: 3, mode: 'template', world: 'greymoor', rule: 'dnd2024_srd', name: 'Fog', description: 'Background', difficulty: '标准', solo: true,
  openRoom: false, narrativePerspective: 'immersive', narrativePerspectiveTouched: false, gmStyleFollowWorld: true,
  gmStyle: { tone: '', verbosity: 'normal', pace: 'normal', custom_instructions: '' }, advancementMode: 'milestone', advancementAuthority: 'ai_gm',
  gameLanguage: 'zh-CN', customName: '', customDesc: '', aiPrompt: '', aiRule: 'dnd2024_srd', aiAutoRule: false, loreChoice: '__builtin__', selectedBookIds: [],
  moduleId: '', playMode: 'free', adventureChoice: '', seed: '', characters: [{ character_name: '冒险者', background: '', identity: {}, attributes: {}, skills: [] }],
  cardControl: ['human'], mapBackgroundChoice: 'auto', ...overrides,
})

describe('create draft session', () => {
  afterEach(() => { clearAllCreateDraftsForTests(); setCreateDraftSession(null) })

  it('keeps fields and step by canonical source and seed without retaining a password', () => {
    setCreateDraftSession('token-a')
    const original = snapshot({ seed: 'seed-a' })
    saveCreateDraft({ source: 'adventure:core:story', seed: 'seed-a' }, original)
    original.gmStyle.tone = 'mutated-after-save'
    original.characters[0]!.identity!.origin = 'mutated-after-save'
    expect(loadCreateDraft({ source: 'adventure:core:story', seed: 'seed-a' })).toMatchObject({ step: 3, name: 'Fog', seed: 'seed-a' })
    expect(loadCreateDraft({ source: 'adventure:core:story', seed: 'seed-a' })?.gmStyle.tone).toBe('')
    expect(JSON.stringify(loadCreateDraft({ source: 'adventure:core:story', seed: 'seed-a' }))).not.toContain('password')
    clearCreateDraft({ source: 'adventure:core:story', seed: 'seed-a' })
    expect(loadCreateDraft({ source: 'adventure:core:story', seed: 'seed-a' })).toBeNull()
  })

  it('isolates drafts across launch source, seed, and authenticated session namespace', () => {
    setCreateDraftSession('token-a')
    saveCreateDraft({ source: 'world:greymoor', seed: 'one' }, snapshot({ name: 'One', seed: 'one' }))
    expect(loadCreateDraft({ source: 'world:other', seed: 'one' })).toBeNull()
    expect(loadCreateDraft({ source: 'world:greymoor', seed: 'two' })).toBeNull()
    setCreateDraftSession('token-b')
    expect(loadCreateDraft({ source: 'world:greymoor', seed: 'one' })).toBeNull()
  })

  it('restores a draft after a real page reload through sessionStorage without files', async () => {
    setCreateDraftSession('token-a')
    saveCreateDraft(
      source,
      snapshot({ name: 'Reload survivor', sceneImageFile: new File(['x'], 'cover.png', { type: 'image/png' }) }),
    )
    flushCreateDraftPersistence()

    const reloaded = await loadPage('token-a')
    const restored = reloaded.loadCreateDraft(source)
    expect(restored).toMatchObject({ name: 'Reload survivor', step: 3 })
    expect(restored?.sceneImageFile).toBeNull()
    // The access token is the user's password, so nothing derived from it is stored.
    expect(storedSessionText()).not.toContain('token-a')
  })

  it('still restores the draft when the identity changed earlier in the same tab', async () => {
    const first = await loadPage('token-a')
    // Logging in again or rotating the access token switches the identity once.
    first.setCreateDraftSession('token-b')
    first.saveCreateDraft(source, snapshot({ name: 'After re-login' }))
    first.flushCreateDraftPersistence()

    const reloaded = await loadPage('token-b')
    expect(reloaded.loadCreateDraft(source)).toMatchObject({ name: 'After re-login', step: 3 })
  })

  it('never restores a draft from before an identity switch, even across a reload', async () => {
    setCreateDraftSession('token-a')
    saveCreateDraft(source, snapshot({ name: 'Old identity' }))
    flushCreateDraftPersistence()
    setCreateDraftSession('token-b')

    const reloaded = await loadPage('token-b')
    expect(reloaded.loadCreateDraft(source)).toBeNull()
    reloaded.setCreateDraftSession('token-a')
    expect(reloaded.loadCreateDraft(source)).toBeNull()
  })

  it('drops persisted drafts for a previous authenticated session', () => {
    setCreateDraftSession('token-a')
    saveCreateDraft(source, snapshot({ name: 'Old session' }))
    flushCreateDraftPersistence()
    expect(sessionStorage.getItem(STORAGE_KEY)).toContain('Old session')

    setCreateDraftSession('token-b')
    expect(sessionStorage.getItem(STORAGE_KEY)).toBe('{}')
    expect(loadCreateDraft(source)).toBeNull()
  })

  it('clears the active session drafts through the auth lifecycle hook', () => {
    setCreateDraftSession('token-a')
    saveCreateDraft({ source: 'world:greymoor', seed: '' }, snapshot())
    clearCreateDraftSession()
    expect(loadCreateDraft({ source: 'world:greymoor', seed: '' })).toBeNull()
  })

  it('clears drafts when the API auth lifecycle receives a token, including the same token again', () => {
    setCreateDraftSession('token-a')
    saveCreateDraft({ source: 'world:greymoor', seed: '' }, snapshot())
    setAccessToken('token-a')
    expect(loadCreateDraft({ source: 'world:greymoor', seed: '' })).toBeNull()
    saveCreateDraft({ source: 'world:greymoor', seed: '' }, snapshot())
    setAccessToken('token-a')
    expect(loadCreateDraft({ source: 'world:greymoor', seed: '' })).toBeNull()
  })
})
