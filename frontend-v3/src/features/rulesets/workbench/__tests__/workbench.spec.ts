import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { RULE, harness, memoryStorage, resetPlanIds } from './helpers'
import { draftStorageKey, legacyDraftStorageKey, saveDraft } from '../storage'
import { isRequirementExpanded, pageForRequirement, type WorkbenchPage } from '../uiState'
import type { PersonaSlotKey } from '../types.gen'

const IDENTITY = { ruleId: RULE, contentLocale: 'zh-CN', scope: 'new' }

describe('character workbench lifecycle and draft state', () => {
  beforeEach(() => {
    resetPlanIds()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('restores the stored draft even when initialDraft is provided', () => {
    const storage = memoryStorage()
    saveDraft(storage, IDENTITY, { locale: 'zh-CN', name: 'Stored' }, () => 1)
    const h = harness({ storage, initialDraft: { locale: 'zh-CN', name: 'Server Draft' } })
    expect(h.store.restored.value).toBe(true)
    expect(h.store.restoredFromLegacy.value).toBe(false)
    expect(h.store.draft.value.name).toBe('Stored')
  })

  it('uses initialDraft when nothing is stored and falls back to emptyDraft', () => {
    const withInitial = harness({ initialDraft: { name: 'Draft From Server' } })
    expect(withInitial.store.restored.value).toBe(false)
    expect(withInitial.store.draft.value.name).toBe('Draft From Server')
    expect(withInitial.store.draft.value.locale).toBe('zh-CN')

    const fresh = harness()
    expect(fresh.store.restored.value).toBe(false)
    expect(fresh.store.draft.value.locale).toBe('zh-CN')
    expect(fresh.store.draft.value.ability_method).toBe('standard_array')
    expect('ability_roll' in fresh.store.draft.value).toBe(false)
  })

  it('migrates a legacy v2 draft into the new envelope once', () => {
    const storage = memoryStorage()
    storage.data.set(legacyDraftStorageKey(RULE, 'zh-CN'), JSON.stringify({ locale: 'zh-CN', name: 'Legacy Hero' }))
    const h = harness({ storage })
    expect(h.store.restored.value).toBe(true)
    expect(h.store.restoredFromLegacy.value).toBe(true)
    expect(h.store.draft.value.name).toBe('Legacy Hero')
    expect(storage.data.has(draftStorageKey(IDENTITY))).toBe(true)
  })

  it('opens with plan then evaluate using the contract request shapes', async () => {
    const h = harness()
    await h.store.open()
    expect(h.planCalls).toHaveLength(1)
    expect(h.planCalls[0].mode).toBe('creation')
    expect(h.planCalls[0].target_level).toBe(1)
    expect('target' in h.planCalls[0]).toBe(false)
    expect((h.planCalls[0].draft as Record<string, unknown>).locale).toBe('zh-CN')
    expect(h.evalCalls).toHaveLength(1)
    expect(h.evalCalls[0].plan_id).toBe(h.store.plan.value!.plan_id)
    expect(h.evalCalls[0].draft_revision).toBe(0)
    expect(h.store.planStatus.value).toBe('fresh')
    expect(h.store.evaluationStatus.value).toBe('fresh')
    expect(h.store.draftRevision.value).toBe(0)
  })

  it('sends target and targetLevel for advancement plans and evaluations', async () => {
    const target = { kind: 'card' as const, card_id: 'card-1' }
    const h = harness({ mode: 'advancement', target, targetLevel: 4 })
    await h.store.open()
    expect(h.planCalls[0]).toMatchObject({ mode: 'advancement', target_level: 4, target })
    expect(h.evalCalls[0].target).toEqual(target)
  })

  it('requires target and targetLevel for advancement stores', () => {
    expect(() => harness({ mode: 'advancement' })).toThrow()
    expect(() => harness({ mode: 'advancement', target: { kind: 'card', card_id: 'c' } })).toThrow()
  })

  it('bumps draftRevision, marks evaluation stale and coalesces into one evaluate', async () => {
    const h = harness()
    await h.store.open()
    expect(h.store.setDraftField('name', 'Aria')).toBe(true)
    expect(h.store.draftRevision.value).toBe(1)
    expect(h.store.evaluationStatus.value).toBe('stale')
    expect(h.evalCalls).toHaveLength(1)
    expect(h.store.setDraftField('name', 'Aria')).toBe(false)
    expect(h.store.draftRevision.value).toBe(1)
    h.store.setDraftField('persona.flaws', 'Reckless')
    expect(h.store.draftRevision.value).toBe(2)
    await h.store.flushScheduled()
    expect(h.evalCalls).toHaveLength(2)
    expect(h.evalCalls[1].draft_revision).toBe(2)
    expect((h.evalCalls[1].draft as Record<string, unknown>).name).toBe('Aria')
    expect(((h.evalCalls[1].draft as Record<string, unknown>).persona as Record<string, unknown>).flaws).toBe('Reckless')
    expect(h.store.evaluationStatus.value).toBe('fresh')
    await h.store.flushScheduled()
    expect(h.evalCalls).toHaveLength(2)
  })

  it('patches top-level keys shallowly and deletes with undefined', async () => {
    const h = harness()
    await h.store.open()
    expect(h.store.patchDraft({ name: 'Aria', alignment: 'neutral' })).toBe(true)
    expect(h.store.draftRevision.value).toBe(1)
    expect(h.store.draft.value.name).toBe('Aria')
    const revision = h.store.draftRevision.value
    expect(h.store.patchDraft({ name: 'Aria' })).toBe(false)
    expect(h.store.draftRevision.value).toBe(revision)
    expect(h.store.patchDraft({ alignment: undefined })).toBe(true)
    expect('alignment' in h.store.draft.value).toBe(false)
    expect(() => h.store.patchDraft(null as unknown as Record<string, unknown>)).toThrow()
  })

  it('debounces rapid mutations into a single evaluate with the latest draft', async () => {
    vi.useFakeTimers()
    const h = harness({ debounceMs: 150 })
    await h.store.open()
    const before = h.evalCalls.length
    h.store.setDraftField('name', 'A')
    h.store.setDraftField('name', 'AB')
    h.store.setDraftField('name', 'ABC')
    expect(h.evalCalls.length).toBe(before)
    await vi.advanceTimersByTimeAsync(149)
    expect(h.evalCalls.length).toBe(before)
    await vi.advanceTimersByTimeAsync(1)
    expect(h.evalCalls.length).toBe(before + 1)
    const last = h.evalCalls[h.evalCalls.length - 1]
    expect(last.draft_revision).toBe(3)
    expect((last.draft as Record<string, unknown>).name).toBe('ABC')
    expect(h.store.evaluationStatus.value).toBe('fresh')
  })

  it('undoDraft and redoDraft bump revision and re-evaluate without touching ui state', async () => {
    const h = harness()
    await h.store.open()
    h.store.setDepth('full')
    h.store.setDraftField('name', 'X')
    await h.store.flushScheduled()
    expect(h.store.draftRevision.value).toBe(1)
    expect(h.store.undoDraft()).toBe(true)
    expect(h.store.draft.value.name).toBe('')
    expect(h.store.draftRevision.value).toBe(2)
    expect(h.store.ui.value.depth).toBe('full')
    expect(h.store.canRedoDraft.value).toBe(true)
    await h.store.flushScheduled()
    expect((h.evalCalls[h.evalCalls.length - 1].draft as Record<string, unknown>).name).toBe('')
    expect(h.store.redoDraft()).toBe(true)
    expect(h.store.draft.value.name).toBe('X')
    expect(h.store.draftRevision.value).toBe(3)
    expect(h.store.canRedoDraft.value).toBe(false)
    expect(h.store.redoDraft()).toBe(false)
    expect(h.store.undoDraft()).toBe(true)
    expect(h.store.undoDraft()).toBe(false)

    const revisionBeforeUi = h.store.draftRevision.value
    h.store.setDepth('guided')
    expect(h.store.undoUi()).toBe(true)
    expect(h.store.ui.value.depth).toBe('full')
    expect(h.store.draftRevision.value).toBe(revisionBeforeUi)
    expect(h.store.draft.value.name).toBe('')
  })

  it('keeps overrides across depth changes and clears them back to the default', async () => {
    const h = harness()
    await h.store.open()
    h.store.toggleOverride('persona', false)
    h.store.setDepth('full')
    expect(h.store.ui.value.overrides).toEqual({ persona: false })
    const personaReq = h.store.personaRequirement.value!
    expect(isRequirementExpanded(personaReq, h.store.ui.value)).toBe(false)
    h.store.setDepth('guided')
    expect(h.store.ui.value.overrides).toEqual({ persona: false })
    expect(isRequirementExpanded(personaReq, h.store.ui.value)).toBe(false)
    expect(h.store.clearOverride('persona')).toBe(true)
    expect(h.store.clearOverride('persona')).toBe(false)
    expect(isRequirementExpanded(personaReq, h.store.ui.value)).toBe(false)
    h.store.setDepth('full')
    expect(isRequirementExpanded(personaReq, h.store.ui.value)).toBe(true)
    expect(isRequirementExpanded({ ...personaReq, default_layer: 'full' }, {
      depth: 'guided', page: 'overview', overrides: {},
    })).toBe(true)
  })

  it('follows requirement and draft-field page mappings with independent ui history', async () => {
    const h = harness()
    await h.store.open()
    const spellReq = h.store.plan.value!.requirements.find((row) => row.kind === 'spell')!
    expect(pageForRequirement(spellReq)).toBe('spells')
    expect(h.store.followRequirement(spellReq)).toBeUndefined()
    expect(h.store.ui.value.page).toBe('spells')
    expect(h.store.canUndoUi.value).toBe(true)
    expect(h.store.ui.value.overrides).toEqual({})
    expect(h.store.undoUi()).toBe(true)
    expect(h.store.ui.value.page).toBe('overview')
    expect(h.store.redoUi()).toBe(true)
    expect(h.store.ui.value.page).toBe('spells')
    h.store.followDraftField('background_ref')
    expect(h.store.ui.value.page).toBe('persona')
    h.store.followDraftField('alignment')
    expect(h.store.ui.value.page).toBe('persona')
    expect(h.store.setPage('bogus' as unknown as WorkbenchPage)).toBe(false)
    expect(h.store.ui.value.page).toBe('persona')
    expect(h.store.setPage('features', { record: false })).toBe(true)
    expect(h.store.ui.value.page).toBe('features')
    expect(h.store.undoUi()).toBe(true)
    expect(h.store.ui.value.page).toBe('spells')
  })

  it('writes persona fields and projects the persona requirement from the server plan', async () => {
    const h = harness()
    await h.store.open()
    const personaReq = h.store.personaRequirement.value!
    expect(personaReq.persona?.total_limit).toBe(400)
    expect(personaReq.persona?.slots?.[0].limit).toBe(60)
    expect(personaReq.persona?.suggestions?.[0].text).toBe('Reckless')
    expect(h.store.setPersonaField('flaws', 'Reckless')).toBe(true)
    expect(h.store.draftRevision.value).toBe(1)
    expect((h.store.draft.value.persona as Record<string, unknown>).flaws).toBe('Reckless')
    await h.store.flushScheduled()
    const lastStep = h.evalCalls[h.evalCalls.length - 1]
    expect(((lastStep.draft as Record<string, unknown>).persona as Record<string, unknown>).flaws).toBe('Reckless')
    expect(h.store.setPersonaField('flaws', 'Reckless')).toBe(false)
    expect(() => h.store.setPersonaField('bad' as PersonaSlotKey, 'x')).toThrow()
  })
})
