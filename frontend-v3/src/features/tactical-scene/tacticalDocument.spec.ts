import { describe, expect, it } from 'vitest'
import {
  WALL_BLOCKS_RESTRICTION,
  createBlankSceneDocument,
  createLightDocument,
  createSceneHistory,
  createTokenDocument,
  createWallDocument,
  diceframeActorRef,
  dispositionToInt,
  mergeLightPatch,
  mergeTokenPatch,
  mergeWallPatch,
  nextDoorToggleState,
} from './tacticalDocument'

describe('tacticalDocument', () => {
  it('applies default movement & sight blocking restrictions on newly drawn walls', () => {
    const wall = createWallDocument({
      canonical_id: 'wall-1',
      endpoints: { x0: 100, y0: 200, x1: 300, y1: 200 },
    })
    expect(wall.canonical_id).toBe('wall-1')
    expect(wall.door).toBe(0)
    expect(wall.door_state).toBe(0)
    expect(wall.restrictions).toEqual({
      move: WALL_BLOCKS_RESTRICTION,
      sight: WALL_BLOCKS_RESTRICTION,
      sound: 0,
      light: 0,
    })
  })

  it('clamps door type and resets door_state to 0 when converting a door back to a wall', () => {
    const door = createWallDocument({
      canonical_id: 'door-1',
      endpoints: { x0: 0, y0: 0, x1: 100, y1: 0 },
      door: 1,
      door_state: 1,
    })
    expect(door.door).toBe(1)
    expect(door.door_state).toBe(1)

    const reverted = mergeWallPatch(door, { door: 0 })
    expect(reverted.door).toBe(0)
    expect(reverted.door_state).toBe(0)
    expect((reverted.restrictions as Record<string, number>).move).toBe(WALL_BLOCKS_RESTRICTION)
  })

  it('toggles door state between closed/locked and open', () => {
    expect(nextDoorToggleState(0)).toBe(1)
    expect(nextDoorToggleState(2)).toBe(1)
    expect(nextDoorToggleState(1)).toBe(0)
  })

  it('updates token size, disposition, and display name cleanly without mutating original', () => {
    const token = createTokenDocument({
      canonical_id: 'tok-1',
      name: 'Guard',
      disposition: 'neutral',
      position: { x: 100, y: 100 },
    })
    const patched = mergeTokenPatch(token, {
      name: 'Captain',
      disposition: 'friendly',
      size: { width: 2, height: 2 },
      actor_ref: diceframeActorRef('g1', 'player', 'u1'),
    })
    expect((token.display as Record<string, unknown>).name).toBe('Guard')
    expect((patched.display as Record<string, unknown>).name).toBe('Captain')
    expect((patched.extensions as Record<string, unknown>).name).toBe('Captain')
    expect(patched.disposition).toBe(1)
    expect(patched.size).toEqual({ width: 2, height: 2 })
    expect(patched.actor_ref).toEqual({
      source_kind: 'diceframe',
      source_id: 'g1',
      kind: 'player',
      id: 'u1',
      digest: '',
    })
    expect(dispositionToInt('secret')).toBe(-2)
    expect(dispositionToInt('hostile')).toBe(-1)
  })

  it('merges light radius patches without dropping sibling radius fields', () => {
    const light = createLightDocument({
      canonical_id: 'light-1',
      position: { x: 50, y: 60 },
      radius: { dim: 40, bright: 20 },
    })
    const patched = mergeLightPatch(light, { radius: { dim: 60 }, color: '#8ab8ff' })
    expect(patched.radius).toEqual({ dim: 60, bright: 20 })
    expect(patched.color).toBe('#8ab8ff')
  })

  it('supports document-level Undo/Redo with deep-cloned snapshots and history limit', () => {
    const history = createSceneHistory<Record<string, unknown>>(2)
    const v0 = createBlankSceneDocument('scene-1', 'Hall v0')
    const v1 = createBlankSceneDocument('scene-1', 'Hall v1')
    const v2 = createBlankSceneDocument('scene-1', 'Hall v2')
    const v3 = createBlankSceneDocument('scene-1', 'Hall v3')

    expect(history.canUndo()).toBe(false)
    expect(history.canRedo()).toBe(false)

    history.push(v0)
    v0.display_name = 'MUTATED_AFTER_PUSH'
    history.push(v1)
    history.push(v2) // limit=2 evicts v0

    expect(history.undoCount()).toBe(2)

    const back1 = history.undo(v3)
    expect(back1?.display_name).toBe('Hall v2')
    expect(history.canRedo()).toBe(true)

    const back2 = history.undo(back1!)
    expect(back2?.display_name).toBe('Hall v1')
    expect(history.canUndo()).toBe(false)
    expect(history.undo(back2!)).toBeNull()

    const forward = history.redo(back2!)
    expect(forward?.display_name).toBe('Hall v2')

    // Pushing a new change clears the redo stack
    history.push(forward!)
    expect(history.canRedo()).toBe(false)
    history.clear()
    expect(history.canUndo()).toBe(false)
  })
})
