import { describe, expect, it, vi } from 'vitest'
import { createHd2dTouchGestures, findBuildingIdFromHits } from '../hd2d/hd2dTouchGestures'
import type * as THREE from 'three'

describe('createHd2dTouchGestures', () => {
  it('computes pinch zoom multiplier and two-finger horizontal yaw delta', () => {
    const onPinchZoom = vi.fn()
    const onTwoFingerYaw = vi.fn()
    const onMultiTouchStart = vi.fn()
    const tracker = createHd2dTouchGestures({ onPinchZoom, onTwoFingerYaw, onMultiTouchStart })

    expect(tracker.onPointerDown({ pointerId: 1, clientX: 100, clientY: 200, pointerType: 'touch' })).toBe(false)
    expect(tracker.onPointerDown({ pointerId: 2, clientX: 200, clientY: 200, pointerType: 'touch' })).toBe(true)
    expect(onMultiTouchStart).toHaveBeenCalledOnce()
    expect(tracker.isMultiTouch).toBe(true)

    // Spread fingers from distance 100 -> 200 (zoom in => multiplier 0.5) and shift midpoint right by +20
    expect(tracker.onPointerMove({ pointerId: 2, clientX: 300, clientY: 200, pointerType: 'touch' })).toBe(true)
    expect(onPinchZoom).toHaveBeenCalledWith(0.5)
    expect(onTwoFingerYaw).toHaveBeenCalledWith(50)

    // Lifting first finger still suppresses tap until all pointers lift
    expect(tracker.onPointerUp({ pointerId: 2 })).toEqual({ wasMultiTouch: true, remaining: 1 })
    expect(tracker.isMultiTouch).toBe(true)
    expect(tracker.onPointerUp({ pointerId: 1 })).toEqual({ wasMultiTouch: true, remaining: 0 })
    expect(tracker.isMultiTouch).toBe(false)

    // Next single tap is not treated as multi-touch
    expect(tracker.onPointerDown({ pointerId: 3, clientX: 120, clientY: 120, pointerType: 'touch' })).toBe(false)
    expect(tracker.onPointerUp({ pointerId: 3 })).toEqual({ wasMultiTouch: false, remaining: 0 })
  })

  it('cleans up multi-touch state on pointercancel', () => {
    const tracker = createHd2dTouchGestures({ onPinchZoom: vi.fn(), onTwoFingerYaw: vi.fn() })
    tracker.onPointerDown({ pointerId: 1, clientX: 10, clientY: 10, pointerType: 'touch' })
    tracker.onPointerDown({ pointerId: 2, clientX: 50, clientY: 10, pointerType: 'touch' })
    expect(tracker.activeCount).toBe(2)

    tracker.onPointerCancel({ pointerId: 1 })
    tracker.onPointerCancel({ pointerId: 2 })
    expect(tracker.activeCount).toBe(0)
    expect(tracker.isMultiTouch).toBe(false)
  })
})

describe('findBuildingIdFromHits', () => {
  it('walks ancestor chain to locate buildingId in userData', () => {
    const parent = { userData: { buildingId: 'tavern_1' }, parent: null }
    const child = { userData: {}, parent }
    const hits = [{ object: child }] as unknown as THREE.Intersection[]
    expect(findBuildingIdFromHits(hits)).toBe('tavern_1')
    expect(findBuildingIdFromHits([])).toBe('')
  })
})
