import { ref, nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { GameplayResponse } from '@/api/modules/rulesetGameplay'
import {
  extractOpenScene,
  extractPendingDecisions,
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
})
