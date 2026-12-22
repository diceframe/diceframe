import { describe, expect, it } from 'vitest'
import {
  advanceTurn,
  buildInitialTurnTracker,
  canMoveTurnToken,
  readManualTurnTracker,
  setCurrentTurn,
  turnTokens,
} from '../tacticalTurn'

const scene = {
  placeables: {
    tokens: {
      enemy: {
        canonical_id: 'enemy',
        display: { name: '哥布林' },
        disposition: -1,
      },
      hero: {
        canonical_id: 'hero',
        display: { name: '艾琳' },
        disposition: 1,
        actor_ref: { kind: 'player', id: 'p1' },
      },
      hidden: {
        canonical_id: 'hidden',
        display: { name: '隐藏' },
        disposition: 1,
        hidden: true,
      },
    },
  },
  flags: {
    table_turn: { active: true, order: ['hero', 'enemy'], current: 1, round: 2, acted: ['hero'] },
  },
}

describe('manual tactical turn tracker', () => {
  it('reads tracker state and orders visible tokens with players before enemies', () => {
    expect(turnTokens(scene).map(token => token.id)).toEqual(['hero', 'enemy'])
    expect(readManualTurnTracker(scene)).toEqual({
      active: true,
      order: ['hero', 'enemy'],
      current: 1,
      round: 2,
      acted: ['hero'],
    })
    expect(readManualTurnTracker({ turn_tracker: { active: true, order: ['enemy'], current: 4, round: 1 } })).toEqual({
      active: true,
      order: ['enemy'],
      current: 0,
      round: 1,
      acted: [],
    })
    expect(readManualTurnTracker(null)).toBeNull()
  })

  it('builds an initial order, jumps to a token, and advances rounds with acted marks', () => {
    const initial = buildInitialTurnTracker(scene)
    expect(initial).toEqual({
      active: true,
      order: ['hero', 'enemy'],
      current: 0,
      round: 1,
      acted: [],
    })
    const selected = setCurrentTurn(initial, 1)
    expect(selected.current).toBe(1)
    const wrapped = advanceTurn(initial, 1)
    expect(wrapped).toEqual({
      active: true,
      order: ['hero', 'enemy'],
      current: 1,
      round: 1,
      acted: ['hero'],
    })
    expect(advanceTurn(wrapped, 1)).toEqual({
      active: true,
      order: ['hero', 'enemy'],
      current: 0,
      round: 2,
      acted: [],
    })
    expect(advanceTurn(wrapped, -1)).toEqual({
      active: true,
      order: ['hero', 'enemy'],
      current: 0,
      round: 1,
      acted: [],
    })
  })

  it('only lets a seat move their own bound token on their active turn', () => {
    const active = { ...scene, flags: { table_turn: { active: true, order: ['hero', 'enemy'], current: 0, round: 1, acted: [] } } }
    expect(canMoveTurnToken(active, 'hero', false, 'p1')).toBe(true)
    expect(canMoveTurnToken(active, 'hero', false, 'p2')).toBe(false)
    expect(canMoveTurnToken(active, 'enemy', false, 'p1')).toBe(false)
    expect(canMoveTurnToken(active, 'hero', true, '')).toBe(true)
    const inactive = { ...scene, flags: { table_turn: { active: false, order: ['hero', 'enemy'], current: 0, round: 1, acted: [] } } }
    expect(canMoveTurnToken(inactive, 'hero', false, 'p1')).toBe(false)
  })
})
