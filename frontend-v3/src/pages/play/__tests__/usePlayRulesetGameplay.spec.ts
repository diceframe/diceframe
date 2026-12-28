import { ref, nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { GameplayResponse } from '@/api/modules/rulesetGameplay'
import { useToastStore } from '@/stores/useToastStore'
import {
  extractOpenScene,
  extractPendingDecisions,
  supportsAuthoritativeIntents,
  usePlayRulesetGameplay,
} from '../usePlayRulesetGameplay'

const mockAvailableActions = vi.fn()
const mockSubmitIntent = vi.fn()
const mockResolveDecision = vi.fn()

vi.mock('@/api/modules/rulesetGameplay', () => ({
  rulesetGameplayApi: {
    availableActions: (...args: unknown[]) => mockAvailableActions(...args),
    submitIntent: (...args: unknown[]) => mockSubmitIntent(...args),
    resolveDecision: (...args: unknown[]) => mockResolveDecision(...args),
  },
}))

describe('usePlayRulesetGameplay', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    mockAvailableActions.mockReset()
    mockSubmitIntent.mockReset()
    mockResolveDecision.mockReset()
  })

  it('extractPendingDecisions prioritizes decision.resolve available_actions over fallback arrays', () => {
    const res: GameplayResponse = {
      available_actions: [
        { type: 'decision.resolve', decisions: [{ decision_id: 'd-action', kind: 'hit_trigger' }] },
      ],
      gameplay: {
        combat: {
          status: 'active',
          pending_decisions: [{ decision_id: 'd-fallback', kind: 'check_window' }],
        },
      },
    }
    expect(extractPendingDecisions(res).map(d => d.decision_id)).toEqual(['d-action'])
  })

  it('extractPendingDecisions falls back to combat.pending_decisions', () => {
    const res: GameplayResponse = {
      gameplay: {
        combat: {
          status: 'active',
          pending_decisions: [{ decision_id: 'd-combat', kind: 'hit_reaction_spell' }],
        },
      },
    }
    expect(extractPendingDecisions(res).map(d => d.decision_id)).toEqual(['d-combat'])
    expect(extractPendingDecisions(null)).toEqual([])
  })

  it('extractOpenScene returns scene only when occurrence_id is present', () => {
    const withScene: GameplayResponse = {
      gameplay: {
        scene: {
          id: 'road-1',
          occurrence_id: 'occ-9',
          premise: 'Wolves block the bridge.',
          at_ref: 'loc-1',
          remaining_minutes: 30,
          present: [],
        },
      },
    }
    expect(extractOpenScene(withScene)?.occurrence_id).toBe('occ-9')
    expect(extractOpenScene({ gameplay: { scene: { premise: 'missing id' } } })).toBeNull()
    expect(extractOpenScene(null)).toBeNull()
  })

  it('loads gameplay, resets combatSplitActive when combat ends, and submits intents/decisions', async () => {
    const gameKey = ref('g-1')
    const onRefresh = vi.fn()
    mockAvailableActions.mockResolvedValue({
      gameplay: {
        state_version: 7,
        combat: {
          status: 'active',
          actors: [{ actor_id: 'player:u1', name: 'Hero' }],
          pending_decisions: [{ decision_id: 'dec-1', kind: 'hit_trigger' }],
        },
      },
    })

    const state = usePlayRulesetGameplay(gameKey, onRefresh)
    await state.loadGameplay()

    expect(state.combatActive.value).toBe(true)
    expect(state.combatStateVersion.value).toBe(7)
    expect(state.pendingDecisions.value).toHaveLength(1)
    expect(state.combatActors.value[0]?.name).toBe('Hero')

    state.combatSplitActive.value = true
    mockSubmitIntent.mockResolvedValue({
      ok: true,
      gameplay: {
        state_version: 8,
        combat: { status: 'ended', actors: [] },
      },
    })

    await state.submitRulesetIntent({ type: 'combat.end' })
    await nextTick()

    expect(mockSubmitIntent).toHaveBeenCalledWith(
      'g-1',
      expect.objectContaining({ type: 'combat.end', expected_version: 7 }),
    )
    expect(onRefresh).toHaveBeenCalledTimes(1)
    expect(state.combatActive.value).toBe(false)
    expect(state.combatSplitActive.value).toBe(false)

    mockResolveDecision.mockResolvedValue({
      ok: true,
      gameplay: { state_version: 9, combat: { status: 'active', actors: [] } },
    })
    await state.resolveCombatDecision({ decision_id: 'dec-1', kind: 'hit_trigger' }, 'done')
    expect(mockResolveDecision).toHaveBeenCalledWith(
      'g-1',
      'dec-1',
      expect.objectContaining({
        type: 'decision.resolve',
        decision_id: 'dec-1',
        option: 'done',
        expected_version: 8,
      }),
    )
    expect(onRefresh).toHaveBeenCalledTimes(2)
  })

  it('applyGameplayPayload replaces gameplay and clears stale top-level decisions/actions', async () => {
    const gameKey = ref('g-1')
    mockAvailableActions.mockResolvedValue({
      gameplay: {
        state_version: 5,
        combat: {
          status: 'active',
          pending_decisions: [{ decision_id: 'old-dec', kind: 'hit_trigger' }],
        },
      },
      available_actions: [
        { type: 'decision.resolve', decisions: [{ decision_id: 'old-avail', kind: 'hit_trigger' }] },
      ],
    })

    const state = usePlayRulesetGameplay(gameKey, vi.fn())
    await state.loadGameplay()
    expect(state.pendingDecisions.value.map(d => d.decision_id)).toEqual(['old-avail'])
    expect(state.combatActive.value).toBe(true)

    // Fresh payload with no pending decisions must not inherit old top-level fields.
    state.applyGameplayPayload({
      state_version: 6,
      combat: { status: 'active', pending_decisions: [] },
    })
    expect(state.gameplayRes.value?.available_actions).toBeUndefined()
    expect(state.pendingDecisions.value).toEqual([])
    expect(state.combatStateVersion.value).toBe(6)

    // Fresh payload decisions/actions are visible without stale shadowing.
    state.applyGameplayPayload({
      state_version: 7,
      available_actions: [
        { type: 'decision.resolve', decisions: [{ decision_id: 'new-avail', kind: 'hit_trigger' }] },
      ],
      combat: {
        status: 'active',
        pending_decisions: [{ decision_id: 'new-combat', kind: 'check_window' }],
      },
    })
    expect(state.pendingDecisions.value.map(d => d.decision_id)).toEqual(['new-avail'])
    expect(state.combatStateVersion.value).toBe(7)

    // Combat ending in the payload must clear old combat state instead of falling back to it.
    state.applyGameplayPayload({
      state_version: 8,
      combat: { status: 'none', pending_decisions: [] },
    })
    expect(state.combatActive.value).toBe(false)
    expect(state.pendingDecisions.value).toEqual([])

    state.applyGameplayPayload(null)
    expect(state.gameplayRes.value).toBeNull()
    expect(state.hasAuthoritativeCombat.value).toBe(false)
    expect(state.pendingDecisions.value).toEqual([])
  })

  it('submits combat chat through the shared intent pipeline with the current state version', async () => {
    const gameKey = ref('g-1')
    const onRefresh = vi.fn()
    mockAvailableActions.mockResolvedValue({
      gameplay: { state_version: 7, combat: { status: 'active', actors: [] } },
    })
    const state = usePlayRulesetGameplay(gameKey, onRefresh)
    await state.loadGameplay()
    mockSubmitIntent.mockResolvedValue({
      ok: true,
      gameplay: { state_version: 8, combat: { status: 'active', actors: [] } },
    })

    const result = await state.submitCombatMessage('Raise shield')

    expect(result).toEqual({ ok: true })
    expect(mockSubmitIntent).toHaveBeenCalledWith('g-1', expect.objectContaining({
      type: 'combat.message',
      text: 'Raise shield',
      expected_version: 7,
      intent_id: expect.any(String),
    }))
    expect(state.combatStateVersion.value).toBe(8)
    expect(onRefresh).toHaveBeenCalledTimes(1)
  })

  it('keeps failed combat chat unacknowledged, toasts the error, and reloads gameplay', async () => {
    const gameKey = ref('g-1')
    const onRefresh = vi.fn()
    mockAvailableActions.mockResolvedValue({
      gameplay: { state_version: 7, combat: { status: 'active', actors: [] } },
    })
    const state = usePlayRulesetGameplay(gameKey, onRefresh)
    await state.loadGameplay()

    mockSubmitIntent.mockResolvedValueOnce({ ok: false, error: 'invalid target', code: 'bad_intent' })
    const failed = await state.submitCombatMessage('Attack the shadow')
    expect(failed).toEqual({ ok: false, code: 'bad_intent', message: 'invalid target' })
    expect(onRefresh).not.toHaveBeenCalled()
    expect(state.combatStateVersion.value).toBe(7)

    mockSubmitIntent.mockRejectedValueOnce(new Error('network down'))
    const errored = await state.submitCombatMessage('Attack again')
    expect(errored.ok).toBe(false)
    expect(errored.message).toBe('network down')
    expect(mockAvailableActions).toHaveBeenCalledTimes(2)
    expect(onRefresh).not.toHaveBeenCalled()
    const toast = useToastStore()
    expect(toast.items.some(item => item.kind === 'error' && item.text === 'invalid target')).toBe(true)
    expect(toast.items.some(item => item.kind === 'error' && item.text === 'network down')).toBe(true)
  })

  it('guards combat chat while another intent is busy', async () => {
    const gameKey = ref('g-1')
    mockAvailableActions.mockResolvedValue({
      gameplay: { state_version: 7, combat: { status: 'active', actors: [] } },
    })
    const state = usePlayRulesetGameplay(gameKey, vi.fn())
    await state.loadGameplay()
    let resolveIntent!: (value: unknown) => void
    mockSubmitIntent.mockImplementation(() => new Promise(resolve => { resolveIntent = resolve }))

    const first = state.submitCombatMessage('First')
    const second = await state.submitCombatMessage('Second')
    expect(second.ok).toBe(false)
    expect(mockSubmitIntent).toHaveBeenCalledTimes(1)
    resolveIntent({ ok: true, gameplay: { state_version: 8, combat: { status: 'active', actors: [] } } })
    expect(await first).toEqual({ ok: true })
  })

  it('applies an in-flight intent response even when a refresh load started concurrently', async () => {
    const gameKey = ref('g-1')
    const onRefresh = vi.fn()
    mockAvailableActions
      .mockResolvedValueOnce({ gameplay: { state_version: 7, combat: { status: 'active', actors: [] } } })
      .mockResolvedValueOnce({ gameplay: { state_version: 7, combat: { status: 'active', actors: [] } } })
    const state = usePlayRulesetGameplay(gameKey, onRefresh)
    await state.loadGameplay()

    let resolveIntent!: (value: unknown) => void
    mockSubmitIntent.mockImplementation(() => new Promise(resolve => { resolveIntent = resolve }))
    const pending = state.submitCombatMessage('Concurrent refresh test')
    const refresh = state.loadGameplay()
    await refresh

    resolveIntent({
      ok: true,
      gameplay: { state_version: 8, combat: { status: 'active', actors: [] } },
    })
    expect(await pending).toEqual({ ok: true })
    expect(state.combatStateVersion.value).toBe(8)
    expect(onRefresh).toHaveBeenCalledTimes(1)
    expect(state.rulesetBusy.value).toBe(false)
  })

  it('prevents a stale load from overwriting a newer mutation response', async () => {
    const gameKey = ref('g-1')
    mockAvailableActions.mockResolvedValueOnce({
      gameplay: { state_version: 7, combat: { status: 'active', actors: [] } },
    })
    const state = usePlayRulesetGameplay(gameKey, vi.fn())
    await state.loadGameplay()

    let resolveStaleLoad!: (value: unknown) => void
    mockAvailableActions.mockImplementationOnce(() => new Promise(resolve => { resolveStaleLoad = resolve }))
    const staleLoad = state.loadGameplay()

    mockSubmitIntent.mockResolvedValue({
      ok: true,
      gameplay: { state_version: 8, combat: { status: 'active', actors: [] } },
    })
    expect(await state.submitCombatMessage('Stale load test')).toEqual({ ok: true })
    expect(state.combatStateVersion.value).toBe(8)

    resolveStaleLoad({ gameplay: { state_version: 7, combat: { status: 'active', actors: [] } } })
    await staleLoad
    expect(state.combatStateVersion.value).toBe(8)
  })

  it('resets busy on game switch and keeps older finally handlers from clearing newer busy state', async () => {
    const gameKey = ref('g-1')
    let resolveOld!: (value: unknown) => void
    let resolveFresh!: (value: unknown) => void
    mockSubmitIntent
      .mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve }))
      .mockImplementationOnce(() => new Promise(resolve => { resolveFresh = resolve }))

    const state = usePlayRulesetGameplay(gameKey, vi.fn())
    const old = state.submitCombatMessage('Old game message')
    expect(state.rulesetBusy.value).toBe(true)

    gameKey.value = 'g-2'
    await nextTick()
    expect(state.rulesetBusy.value).toBe(false)

    const fresh = state.submitCombatMessage('Fresh game message')
    expect(state.rulesetBusy.value).toBe(true)

    resolveOld({
      ok: true,
      gameplay: { state_version: 9, combat: { status: 'active', pending_decisions: [{ decision_id: 'stale' }] } },
    })
    expect(await old).toEqual({ ok: false })
    expect(state.gameplayRes.value).toBeNull()
    expect(state.rulesetBusy.value).toBe(true)

    resolveFresh({ ok: true, gameplay: { state_version: 2, combat: { status: 'active', actors: [] } } })
    expect(await fresh).toEqual({ ok: true })
    expect(state.combatStateVersion.value).toBe(2)
    expect(state.rulesetBusy.value).toBe(false)
  })

  it('ignores intent responses that arrive after the gameKey switched', async () => {
    const gameKey = ref('g-1')
    const onRefresh = vi.fn()
    let resolveIntent!: (value: unknown) => void
    mockSubmitIntent.mockImplementation(() => new Promise(resolve => { resolveIntent = resolve }))

    const state = usePlayRulesetGameplay(gameKey, onRefresh)
    const pending = state.submitCombatMessage('Concurrent refresh test')
    gameKey.value = 'g-2'
    await nextTick()

    resolveIntent({
      ok: true,
      gameplay: { state_version: 9, combat: { status: 'active', pending_decisions: [{ decision_id: 'stale' }] } },
    })
    await pending

    expect(mockSubmitIntent).toHaveBeenCalledTimes(1)
    expect(state.gameplayRes.value).toBeNull()
    expect(state.pendingDecisions.value).toEqual([])
    expect(onRefresh).not.toHaveBeenCalled()
  })

  it('supportsAuthoritativeIntents reflects server-declared capabilities and skips available-actions when unsupported', async () => {
    expect(supportsAuthoritativeIntents(null)).toBe(false)
    expect(supportsAuthoritativeIntents({})).toBe(false)
    expect(supportsAuthoritativeIntents({ ruleset_runtime: { id: 'core:legacy', capabilities: { authoritative_intents: false } } })).toBe(false)
    expect(supportsAuthoritativeIntents({ ruleset_runtime: { id: 'dnd2024', capabilities: { authoritative_intents: true } } })).toBe(true)

    const gameKey = ref('g-freeform')
    const supportsIntents = ref(false)
    const state = usePlayRulesetGameplay(gameKey, vi.fn(), { supportsIntents })

    await state.loadGameplay()
    expect(mockAvailableActions).not.toHaveBeenCalled()
    expect(state.gameplayRes.value).toBeNull()

    supportsIntents.value = true
    mockAvailableActions.mockResolvedValueOnce({ gameplay: { state_version: 3 } })
    await state.loadGameplay()
    expect(mockAvailableActions).toHaveBeenCalledTimes(1)
    expect(state.combatStateVersion.value).toBe(3)
  })
})
